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
import json,hmac,time,re
p=sub=None
try:
 post(op='project',name=name)
 p=next(x['id'] for x in read('projects') if x['name']==name)
 repo='observe-test/'+name
 sub=post('events',op='create',p=p,repo=repo,email=False,topics='push')
 i=sub['id'];url=smoke.public()+'/api/hooks/github/'+i
 def send(repo,key):
  data=json.dumps(dict(repository=dict(full_name=repo),action='updated',padding='a'*65536)).encode()
  headers={'Content-Type':'application/json','X-GitHub-Event':'push','X-GitHub-Delivery':delivery,'X-Hub-Signature-256':'sha256='+hmac.digest(key.encode(),data,'sha256').hex()}
  return requests.post(url,data=data,headers=headers,timeout=10)
 def inbox():
  r=requests.get(base+'events',params=dict(p=p),headers=h,timeout=10)
  r.raise_for_status();return r.json()['events']
 def finished(run):
  for _ in range(10):
   rows=inbox()
   if len(rows)==1 and rows[0]['state']=='done' and rows[0]['run']==run and not rows[0]['mail']:return
   time.sleep(1)
  raise AssertionError('worker')
 delivery=str(uuid.uuid4())
 assert send(repo,'bad').status_code==401
 assert send('other/repo',sub['secret']).status_code==403
 assert not inbox()
 r=send(repo,sub['secret']);assert r.status_code==202
 assert send(repo,sub['secret']).json()['duplicate']
 finished(1)
 post('events',op='replay',event=r.json()['id'],p=p,id=i)
 finished(2)
 post('events',op='update',p=p,id=i,enabled=False)
 assert send(repo,sub['secret']).status_code==404
 print('HTTPS webhook, dedup, inbox, replay, pause PASS')
finally:
 if sub:
  assert re.fullmatch('[a-f0-9]{32}',i) and re.fullmatch('observe-test/check-[a-f0-9]{10}',repo)
  cleanup="""import sqlite3
c=sqlite3.connect('/var/lib/observe-v2/events.db')
i='%s'
assert c.execute('select repo from subscriptions where id=?',(i,)).fetchone()[0]=='%s'
c.execute('delete from inbox where event in (select id from deliveries where sub=?)',(i,))
c.execute('delete from deliveries where sub=?',(i,))
c.execute('delete from audit where sub=?',(i,))
c.execute('delete from subscriptions where id=?',(i,))
c.commit()
"""%(i,repo)
  subprocess.run(['ssh',smoke.ssh(),'python3 -'],input=smoke.render(cleanup).encode(),check=True)
 if p:post(op='drop',id=p)
 post(op='logout')
