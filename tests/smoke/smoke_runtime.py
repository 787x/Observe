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
import time,re
from playwright.sync_api import sync_playwright
p=i=None
def details():
 r=requests.get(base+'flows',params=dict(p=p),headers=h,timeout=12);r.raise_for_status();return r.json()
def flow(op,**x):return post('flows',op=op,p=p,**x)
def wait(rid,state):
 for _ in range(30):
  data=details()
  if any(x['id']==rid and x['state']==state for x in data['runs']):return
  time.sleep(1)
 raise AssertionError('not reached '+state)
try:
 post(op='project',name=name)
 p=next(v['id'] for v in read('projects') if v['name']==name)
 assert not details()['bypass']
 import json
 def live():
  return json.loads(subprocess.check_output(['ssh',smoke.ssh(),f'curl -fsS http://127.0.0.1:13142/compute/{wid}?x=9']))
 w={}
 for factor,expected in [(2,6),(3,123),(4,12)]:
  cfg=dict(mode='manual',grants={},steps=[dict(kind='script',source='result = 0\nfor j in range(4):\n    result += j'),dict(kind='approval',text='deploy?'),dict(kind='deploy',source='result = x * '+str(factor),probe=3,expected=expected)])
  w=flow('save',name=name,config=cfg,**w);wid=w['id']
  flow('enable',id=wid,enabled=True)
  rid=flow('run',id=wid)['id']
  wait(rid,'approval')
  assert details()['runs'][0]['value']==6
  flow('approve',id=wid,run=rid)
  wait(rid,'rolled_back' if factor==3 else 'done')
  result=live()
  assert result['result']==(18 if factor==3 else factor*9)
  print('probe',factor,result)
 flow('revert_service',id=wid)
 assert live()['result']==18
 flow('offline',id=wid)
 print('manual rollback and offline PASS')
finally:
 if p:
  for w in details()['flows']:
   if w['name']==name:flow('enable',id=w['id'],enabled=False)
  assert re.fullmatch('check-[0-9a-f]{10}',name) and type(p)==int and p>1
  cleanup="""import sqlite3
c=sqlite3.connect('/var/lib/observe-v2/execution.db')
p=%d
for i, in c.execute('select id from workflows where name=? and p=?',('%s',p)):
 for t in ('traces','messages'):c.execute('delete from '+t+' where run in (select id from runs where flow=?)',(i,))
 for t in ('versions','runs','slots','services','artifacts'):c.execute('delete from '+t+' where flow=?',(i,))
 c.execute('delete from workflows where id=?',(i,))
for t in ('results','history'):c.execute('delete from '+t+' where job in (select id from jobs where p=?)',(p,))
c.execute('delete from jobs where p=?',(p,))
c.commit()
"""%(p,name)
  subprocess.run(['ssh',smoke.ssh(),'python3 -'],input=smoke.render(cleanup).encode(),check=True)
  if i:post(op='revoke',id=i);post(op='remove',id=i)
  post(op='drop',id=p)
 post(op='logout')
