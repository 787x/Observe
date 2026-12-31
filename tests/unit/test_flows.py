import os,tempfile,sys,hmac,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,execution as e,flows as w,events
  if os.name=='nt':
   # Exercise the dispatcher with fixture output in place of Linux /proc.
   import subprocess, types
   def inspect_process(cmd, **kwargs):
    assert cmd[0]=='/bin/sh' and cmd[-1] in ('system','load')
    output='120 4' if cmd[-1]=='system' else '1 2 3'
    return subprocess.Popen([sys.executable,'-c',f'print("{output}")'],**kwargs)
   e.subprocess=types.SimpleNamespace(**{**vars(subprocess),'Popen':inspect_process})
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private';h={'Origin':'http://127.0.0.1:13020'}
  h['X-Session']=c.post('/api/login',json={'password':'sample'},headers=h).json['token']
  def admin(op,path='flows',code=200,**x):
   r=c.post('/api/'+path,json=dict(p=1,op=op,**x),headers=h);assert r.status_code==code,(op,r.status_code);return r.json
  def state(i):return e.q('select state from runs where id=?',i).fetchone()[0]
  def drive(i):
   for _ in range(12):
    w.advance(i)
    if state(i)=='job':
     e.schedule();e.execute(server.app,'ecs',e.claim('ecs'))
    if state(i) in w.TERMINAL or state(i)=='approval':return state(i)
  sub=admin('create','events',repo='test/release',topics='release')
  admin('client','action',name='ci',id=1)
  key=admin('issue','action',id=1)['secret']
  headers={'X-API-Key':key,'Idempotency-Key':'deployment-test'}
  steps=[dict(kind='check',node='ecs',action='system',field=1),dict(kind='python',expr='x*2'),dict(kind='condition',op='gt',limit=0,otherwise=-1),dict(kind='approval',text='deploy'),dict(kind='release',text='v1'),dict(kind='http',target='heartbeat'),dict(kind='notify',text='done {x}')]
  cfg=dict(mode='event',sub=sub['id'],topic='release',steps=steps,grants={})
  admin('save',name='invalid',config=dict(cfg,steps=[dict(kind='python',expr='open("secret")')]),code=400)
  flow=admin('save',name='demo',config=cfg)
  admin('enable',id=flow['id'],enabled=True,code=403)
  cfg['grants']['trigger']=[w.cap(s) for s in steps]
  flow=admin('save',name='demo',config=cfg,**flow)
  admin('enable',id=1,enabled=True)
  event_version=flow['version']
  body=b'{"repository":{"full_name":"test/release"}}'
  hdr={'X-Hub-Signature-256':'sha256='+hmac.digest(sub['secret'].encode(),body,'sha256').hex(),'X-GitHub-Event':'release','X-GitHub-Delivery':str(uuid.uuid4())}
  for code in [202,200]:assert c.post('/api/hooks/github/'+sub['id'],data=body,headers=hdr,content_type='application/json').status_code==code
  url='/api/v1/1/flows/1/run'
  with server.app.app_context():
   events.tick();w.schedule();w.schedule()
   assert e.q('select count(*) from runs').fetchone()[0]==1
   assert drive(1)=='approval'
   admin('deny',id=1,run=1);assert state(1)=='denied'
   assert not e.q('select 1 from slots').fetchone() and not e.q('select 1 from messages').fetchone()
   admin('bypass',enabled=True)
   assert c.post(url,headers=headers).status_code==403
   cfg['mode']='manual';cfg['grants']['app:1']=cfg['grants']['trigger']
   flow=admin('save',name='demo',config=cfg,**flow)
   admin('enable',id=1,enabled=True)
   r=c.post(url,headers=headers);assert r.status_code==202
   assert c.post(url,headers=headers).json['duplicate']
   w.health=lambda target:200
   assert drive(r.json['id'])=='done'
   assert e.q('select tag from slots').fetchone()[0]=='v1'
   steps[4]['text']='v2';cfg['mode']='timer';cfg['minutes']=1
   flow=admin('save',name='demo',config=cfg,**flow);admin('enable',id=1,enabled=True)
   e.q('update workflows set due=1');w.schedule();w.schedule()
   w.health=lambda target:503
   assert drive(3)=='rolled_back' and e.q('select tag from slots').fetchone()[0]=='v1'
   assert e.q('select count(*) from messages').fetchone()[0]==1
   admin('restore',**flow)
   assert not e.q('select enabled from workflows').fetchone()[0]
  print('PASS signed release, dedup, device check, branch, approval rejection, ACL, idempotency, timer, notification and rollback')

  import numeric
  for bad in ['import os','result = open(1)','result = x.real','result = 1 ** 77']:
   try:numeric.validate(bad)
   except ValueError:pass
   else:raise AssertionError()
  admin('save',name='no-approval',config=dict(mode='manual',grants={},steps=[dict(kind='deploy',source='result=x',probe=0,expected=0)]),code=400)
  import runtime
  with server.app.app_context():
   for v in (1,2,3):
    run=dict(id=100+v,flow=10,v=v)
    runtime.deploy(run,dict(source='result=x',probe=1,expected=1))
    runtime.settle(run,v!=3)
   assert tuple(e.q('select active,prior from services where flow=10').fetchone())==(2,1)
   runtime.revert(10)
   assert runtime.active(10)['v']==1
   # Replay has its own inbox row. Two scheduler passes consume it once.
   e.q('update workflows set enabled=1,version=? where id=1',event_version)
   count=e.q('select count(*) from runs').fetchone()[0]
   admin('replay','events',id=sub['id'],event=1)
   events.tick();w.schedule();w.schedule()
   assert e.q('select count(*) from runs').fetchone()[0]==count+1

   # Old versions keep their original grants, while edits and restores only
   # expose clients that still exist.
   timer=dict(mode='timer',minutes=1,steps=[dict(kind='notify',text='ok')],
              grants={'trigger':['notify'],'app:1':['notify']})
   first=admin('save',name='first',config=timer)
   second=admin('save',name='second',config=timer)
   second=admin('save',name='second',config=timer,**second)
   admin('revoke','action',id=1)
   admin('remove','action',id=1)
   assert w.config(first['id'],1)['grants']=={'trigger':['notify']}
   assert 'app:1' in e.q('select config from versions where flow=? and v=1',first['id']).fetchone()[0]
   restored=admin('restore',**second)
   assert w.config(second['id'],restored['version'])['grants']=={'trigger':['notify']}
   for flow_id in (first['id'],second['id']):
    admin('enable',id=flow_id,enabled=True)
    e.q('update workflows set due=1 where id=?',flow_id)
   original=w.start
   def fail_after_insert(workflow,actor,source):
    result=original(workflow,actor,source)
    if workflow['id']==first['id']:raise RuntimeError('test')
    return result
   w.start=fail_after_insert
   try:w.schedule();w.schedule()
   finally:w.start=original
   assert e.q('select count(*) from runs where flow=?',first['id']).fetchone()[0]==0
   assert e.q('select count(*) from runs where flow=?',second['id']).fetchone()[0]==1
  print('PASS numeric syntax and release gate')
