import tempfile,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,endpoints
  endpoints.data=lambda:dict(data={},links={})
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private'
  h={'Origin':'http://127.0.0.1:13020'}
  def post(path='catalog',expect=200,**args):
   r=c.post('/api/'+path,json=args,headers=h)
   assert r.status_code==expect,(path,r.status_code,expect)
   return r.json
  h['X-Session']=post('login',password='sample')['token']
  assert c.post('/api/action',headers=h,json=[]).status_code==400
  post('action',400,op='issue',id='--1')
  for invalid in ([],{},True,1.5,2**63,'9'*25):
   post('access',400,op='save',id=invalid)
   post('catalog',400,op='preview',id=invalid)
   post('flows',400,op='run',p=1,id=invalid)
   if not isinstance(invalid,str):post('ai/test',400,model=invalid)
  post('ai/config',400,op='save',model='x'*129)
  for order in ('--1',2**70):
   post('services',400,op='save',kind='systemd',target='worker',name='demo',sort_order=order)
  post('services',400,op='save',kind='systemd',target='-bad',name='demo')
  import services
  batches=[]
  def inspect(payload):
   batches.append(len(payload['items']))
   return dict(ok=True,items=[])
  services.call_helper=inspect
  with server.app.app_context():
   server.db().executemany('insert into managed_services(id,name,kind,target) values(?,?,?,?)',
      [(str(i),'demo','systemd',f'worker{i}.service') for i in range(61)])
  assert len(c.get('/api/services',headers=h).json['items'])==61 and batches==[60,1]
  post('action',op='client',id=1,name='demo')
  k=post('action',op='issue',id=1)['secret']
  x=dict(op='save',p=1,slug='health',source='summary',fields=['total'],clients=[1],rpm=1,active=True)
  post(expect=400,**dict(x,fields=['password']))
  x.update(post(**x))
  path='/api/v1/1/health'
  assert c.get(path).status_code==401
  key={'X-API-Key':k}
  assert c.get('/api/v1/2/health',headers=key).status_code==403
  assert c.get(path,headers=key).json['items']==[{'total':0}]
  assert c.get(path,headers=key).status_code==429
  x.update(post(**dict(x,active=False)))
  assert c.get(path,headers=key).status_code==404
  x.update(post(**dict(x,op='rollback')))
  post('action',op='revoke',id=1)
  assert c.get(path,headers=key).status_code==401
  x.update(post(**dict(x,active=False)))
  post(**dict(x,op='delete'))
  print('catalog OK')
  import hmac,time,secrets,base64,server
  server.data=endpoints.data=lambda:dict(data={'a':dict(ok=False),'b':dict(ok=True)},links={})
  with server.app.app_context():server.sql("update clients set scope='status'")
  for method in ['key','device','hmac','oauth','link']:
   key=post('action',op='issue',id=1)['secret']
   post('access',op='save',id=1,method=method if method!='link' else 'key',devices=['a'],links=[],rpm=1)
   route=post(op='save',p=1,slug=method,source='devices',fields=['id','missing'],clients=[1],rpm=1,active=True,options=dict(aliases=dict(id='node')))
   path='/api/v1/1/'+method
   if method=='oauth':
    resp=c.post('/api/oauth/token',data={'grant_type':'client_credentials'},headers={'Authorization':'Basic '+base64.b64encode(('1:'+key).encode()).decode()})
    token=resp.json['access_token']
    assert c.post('/api/oauth/token',data={'grant_type':'client_credentials'},headers={'Authorization':'Basic '+base64.b64encode(('1:'+key).encode()).decode()}).status_code==429
   elif method=='key':token=key
   else:token=post('access',op=method,id=1,route=route['id'])['secret'].split('/')[-1]
   if method=='hmac':
    with server.app.app_context():
     stored=server.sql('select key from signing where c=1').fetchone()[0]
     assert stored.startswith('sealed:v1:') and token not in stored
   def headers(url,method=method,token=token):
    if method=='device':return {'X-Device-Token':token}
    if method!='hmac':return {'Authorization':'Bearer '+token}
    ts=str(int(time.time()));nonce=secrets.token_hex(10)
    msg='\n'.join(['GET',*url.partition('?')[::2],ts,nonce,''])
    return {'Authorization':'HMAC 1:'+hmac.digest(token.encode(),msg.encode(),'sha256').hex(),'X-Time':ts,'X-Nonce':nonce}
   assert c.get(path).status_code==401
   other='/api/v1/2/'+method
   assert c.get(other,headers=headers(other)).status_code==403
   hdr=headers(path)
   resp=c.get(path,headers=hdr)
   if method=='device':
    assert resp.status_code==403
    post('access',400,op='device_read',id=1,read='false')
    post('access',op='device_read',id=1,read=True)
    assert c.get(path,headers=hdr).json['items']==[dict(node='a',missing=True)]
    assert c.get(other,headers=hdr).status_code==403
    assert c.get(path,headers=hdr).headers['Retry-After']=='60'
    post('access',op='device_read',id=1,read=False)
    assert c.get(path,headers=hdr).status_code==403
    post('action',op='revoke',id=1)
    assert c.get(path,headers=headers(path)).status_code==401
    continue
   assert resp.json['items']==[dict(node='a',missing=True)]
   if method=='hmac':assert c.get(path,headers=hdr).status_code==401
   assert c.get(path,headers=headers(path)).status_code==429
   if method=='key':
    url='/api/v1/status?project=1'
    assert len(c.get(url,headers=headers(url)).json['devices'])==1
    assert c.get(url,headers=headers(url)).status_code==429
   post('action',op='revoke',id=1)
   assert c.get(path,headers=headers(path)).status_code==401
   with server.app.app_context():server.sql('delete from calls')
   print(method,'PASS')
  post(op='save',p=1,slug='anon',source='summary',fields=['total'],clients=[],rpm=1,active=True,options=dict(anonymous=True,ids=['a']))
  assert c.get('/api/v1/1/anon').json['items']==[dict(total=1)]
  assert c.get('/api/v1/1/anon').status_code==429
  assert c.get('/api/v1/1/anon',headers={'X-Forwarded-For':'192.0.2.1'}).status_code==200
  with server.app.app_context():
   server.sql('insert into calls values(0,1,0,0,401,0)')
  for p in range(10,20):
   assert c.get(f'/api/v1/status?project={p}').status_code==401
  with server.app.app_context():
   assert not server.sql('select 1 from calls where t=0 or status=401').fetchone()
