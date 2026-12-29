import smoke_config as smoke
import requests,uuid,subprocess
origin=smoke.private()
base=origin+'/api/'
h={'Origin':origin}
def post(path='action',**kw):
 r=requests.post(base+path,json=kw,headers=h,timeout=12)
 r.raise_for_status()
 return r.json()
def read(k):return requests.get(base+'dashboard',headers=h,timeout=12).json()[k]
pw=smoke.password()
h['X-Session']=post('login',password=pw)['token']
name='check-'+uuid.uuid4().hex[:10]
import hmac,time,secrets
url=smoke.public()
p=i=x=None
try:
 post(op='project',name=name)
 p=next(v['id'] for v in read('projects') if v['name']==name)
 post(op='client',id=p,name=name)
 i=next(v['id'] for v in read('clients') if v['p']==p)
 cfg=dict(op='save',p=p,slug='health',fields=['total'],source='summary',clients=[i],active=True,rpm=60,options={'aliases':{'total':'count'}})
 x=post('catalog',**cfg)
 path='/api/v1/'+str(p)+'/health'
 for method in ('oauth','device','hmac','link'):
  k=post(op='issue',id=i)['secret']
  post('access',op='save',id=i,devices=['ecs'],links=[],rpm=60,method='key' if method=='link' else method)
  if method=='oauth':
   r=requests.post(url+'/api/oauth/token',data=dict(grant_type='client_credentials'),auth=(str(i),k),timeout=10)
   r.raise_for_status()
   token=r.json()['access_token']
  else:token=post('access',op=method,id=i,route=x['id'])['secret'].split('/')[-1]
  headers={'Authorization':'Bearer '+token}
  if method=='device':headers={'X-Device-Token':token}
  if method=='hmac':
   ts=str(int(time.time()));nonce=secrets.token_hex(12)
   msg=chr(10).join(['GET',path,'',ts,nonce,''])
   headers={'Authorization':'HMAC '+str(i)+':'+hmac.digest(token.encode(),msg.encode(),'sha256').hex(),'X-Time':ts,'X-Nonce':nonce}
  r=requests.get(url+path,headers=headers,timeout=12);r.raise_for_status()
  assert r.json()['items']==[{'count':1}]
  if method=='hmac':assert requests.get(url+path,headers=headers,timeout=10).status_code==401
  post(op='revoke',id=i)
  assert requests.get(url+path,headers=headers,timeout=12).status_code==401
  print(method,'HTTPS scope and revoke PASS')
finally:
 if x:
  x=post('catalog',**x,**dict(cfg,active=False))
  post('catalog',op='delete',**x)
 if i:
  post(op='revoke',id=i);post(op='remove',id=i)
 if p:post(op='drop',id=p)
 post(op='logout')
