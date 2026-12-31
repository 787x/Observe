import os,tempfile,sys,uuid,hmac,json,time,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,events
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private'
  h={'Origin':'http://127.0.0.1:13020'}
  h['X-Session']=c.post('/api/login',json={'password':'sample'},headers=h).json['token']
  def admin(op,**kw):
   r=c.post('/api/events',json=dict(op=op,p=1,**kw),headers=h);assert r.status_code==200,(op,r.status_code)
   return r.json
  sub=admin('create',repo='owner/test',email=True,topics='push')
  i=sub['id'];d=str(uuid.uuid4())
  def send(repo='owner/test',key=sub['secret'],delivery=d,topic='push',action='created'):
   body=json.dumps(dict(repository=dict(full_name=repo),action=action)).encode()
   headers={'X-Observe-Gateway':'external','X-GitHub-Delivery':delivery,'X-GitHub-Event':topic,'X-Hub-Signature-256':'sha256='+hmac.digest(key.encode(),body,'sha256').hex()}
   return c.post('/api/hooks/github/'+i,data=body,content_type='application/json',headers=headers)
  assert send(key='bad').status_code==401 and send(repo='other/test').status_code==403
  assert send(delivery='not-valid').status_code==400 and send(topic='issues').json['ignored']
  assert not c.get('/api/events?p=1',headers=h).json['events']
  assert send().status_code==202 and send().json['duplicate']
  assert send(action='edited').status_code==409
  admin('update',id=i,email=True,enabled=False)
  assert send().status_code==404
  with server.app.app_context():
   events.tick();assert events.q('select count(*) from inbox').fetchone()[0]==0
  admin('update',id=i,email=True,enabled=True)
  def failure(r):raise OSError()
  with server.app.app_context():
   now=int(time.time());orig=events.summarize;events.summarize=failure
   events.tick(now);assert events.q('select state from deliveries').fetchone()[0]=='retry'
   events.summarize=orig;events.notify=failure
   events.tick(now+32);assert events.q('select state from mail').fetchone()[0]=='retry'
   sent=[];events.notify=lambda r:sent.append(r['delivery'])
   events.tick(now+65);events.tick(now+66)
   assert sent==[d] and events.q('select count(*) from inbox').fetchone()[0]==1
  admin('replay',id=i,event=1)
  with server.app.app_context():
   events.tick();assert len(sent)==2
  assert c.get('/api/events?p=1&page=2',headers=h).json['events']==[]
  assert send(delivery=str(uuid.uuid4())).status_code==202
  with server.app.app_context():
   events.notify=failure
   for t in [0,31,92,213,454]:events.tick(int(time.time())+t)
   assert events.q('select state from mail order by id desc').fetchone()[0]=='failed'
  assert c.get('/api/events?p=1&filter=bad',headers=h).json['total']==1
  admin('retry',id=i,event=2)
  with server.app.app_context():
   events.notify=lambda r:sent.append(r['delivery']);events.tick()
   assert len(sent)==3
  assert c.get('/api/events?p=1&filter=bad',headers=h).json['total']==0
  admin('rotate',id=i);assert send().status_code==401
  Path('pulse').write_text(json.dumps({hashlib.sha256(b'sample').hexdigest():'home'}))
  assert c.post('/api/heartbeat',json=dict(host='home',ts=int(time.time())),headers={'Authorization':'Bearer sample','X-Forwarded-For':'invalid','X-Observe-Gateway':'external'}).status_code==400
  for host,status in [('home',200),('dorm',400)]:
   assert c.post('/api/heartbeat',json=dict(host=host,ts=int(time.time())),headers={'Authorization':'Bearer sample','X-Forwarded-For':'127.0.0.1','X-Observe-Gateway':'external'}).status_code==status
  from unittest.mock import patch,Mock
  Path('forward-pulse').touch()
  Path('hb-local').write_text(json.dumps({'home':'local'}))
  pulse=dict(host='home',ts=int(time.time())+1)
  with patch('requests.post',side_effect=[Mock(status_code=503),Mock(status_code=200)]) as forward:
   for status in (503,200,200):
    assert c.post('/api/heartbeat',json=pulse,headers={'Authorization':'Bearer sample'}).status_code==status
   assert forward.call_count==2
  with server.app.app_context():
   events.q("update mail set state='sending',tries=4,due=1 where id=1")
   events.tick()
   assert tuple(events.q('select state,tries from mail where id=1').fetchone())==('failed',5)
  print('PASS GitHub signature, source, ID, dedup, filter, pause, retry, separate mail, replay, rotation, pulse')
