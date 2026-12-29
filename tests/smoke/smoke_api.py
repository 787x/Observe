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
p=i=x=None
try:
 post(op='project',name=name)
 p=next(v['id'] for v in read('projects') if v['name']==name)
 post(op='client',id=p,name=name)
 i=next(v['id'] for v in read('clients') if v['p']==p)
 key=post(op='issue',id=i)['secret']
 config=dict(op='save',p=p,slug='health',fields=['total'],source='summary',clients=[i],active=True,rpm=1)
 x=post('catalog',**config)
 for src in ['devices','links','summary']:
  x=post('catalog',**x,**dict(config,source=src,fields=['total' if src=='summary' else 'id']))
  print(src,len(post('catalog',op='preview',**x)['items']))
 def call(project,auth=True):
  return requests.get(smoke.public()+f'/api/v1/{project}/health',headers={'Authorization':'Bearer '+key} if auth else {},timeout=10).status_code
 codes=[call(p,False),call(1),call(p),call(p)]
 post(op='revoke',id=i)
 codes.append(call(p))
 print(codes)
 assert codes==[401,403,200,429,401]
finally:
 if x:
  x=post('catalog',**x,**dict(config,active=False))
  post('catalog',op='delete',**x)
 if i:
  post(op='revoke',id=i);post(op='remove',id=i)
 if p:post(op='drop',id=p)
 post(op='logout')
