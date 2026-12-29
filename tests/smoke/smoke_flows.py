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
 with sync_playwright() as pwright:
  b=pwright.chromium.launch(channel='msedge');q=b.new_page(viewport={'width':375,'height':900})
  q.set_default_timeout(15000)
  q.on('pageerror',lambda e:print(str(e)[:120]))
  q.on('dialog',lambda d:d.accept())
  q.goto(origin+'/#workflows')
  q.locator('.login [type=password]').fill(pw);q.locator('.login button').click()
  q.wait_for_selector('.platform select');q.locator('.platform select').first.select_option(label=name)
  def click(s):q.get_by_text(s,exact=True).first.click()
  click('新建工作流');q.get_by_placeholder('工作流名称').fill(name)
  assert q.locator('.step').count()==4
  print('mobile editor',q.evaluate('document.documentElement.scrollWidth'))
  assert q.evaluate('document.documentElement.scrollWidth')==375
  click('保存新版本');click('启用');click('立即运行')
  click('查看并审批');click('批准继续')
  q.get_by_text('已完成',exact=True).first.wait_for()
  q.set_viewport_size(dict(width=1440,height=950))
  assert q.evaluate('document.documentElement.scrollWidth')==1440
  q.locator('header button').last.click();q.wait_for_selector('.login');b.close()
 print('mobile authoring, execution, approval and health PASS')
 w=details()['flows'][0];wid=w['id']
 post(op='client',id=p,name=name)
 i=next(v['id'] for v in read('clients') if v['p']==p)
 token=post(op='issue',id=i)['secret']
 url=smoke.public()+'/api/v1/'+str(p)+'/flows/'+str(wid)+'/run'
 def send():return requests.post(url,headers={'X-API-Key':token,'Idempotency-Key':name},timeout=10)
 assert send().status_code==403
 cfg=dict(mode='manual',steps=[dict(kind='check',node='ecs',action='load',field=0),dict(kind='release',text='candidate'),dict(kind='condition',op='lt',limit=-1,otherwise=-1)],grants={'app:'+str(i):['check:ecs:load','release','condition']})
 flow('save',id=wid,version=w['version'],name=name,config=cfg)
 flow('enable',id=wid,enabled=True)
 r=send();assert r.status_code==202,r.status_code
 assert send().json()['duplicate']
 wait(r.json()['id'],'rolled_back')
 assert not details()['flows'][0]['tag']
 print('HTTPS application grant, deduplication, live SSH and test rollback PASS')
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
 for t in ('versions','runs','slots'):c.execute('delete from '+t+' where flow=?',(i,))
 c.execute('delete from workflows where id=?',(i,))
for t in ('results','history'):c.execute('delete from '+t+' where job in (select id from jobs where p=?)',(p,))
c.execute('delete from jobs where p=?',(p,))
c.commit()
"""%(p,name)
  subprocess.run(['ssh',smoke.ssh(),'python3 -'],input=smoke.render(cleanup).encode(),check=True)
  if i:post(op='revoke',id=i);post(op='remove',id=i)
  post(op='drop',id=p)
 post(op='logout')
