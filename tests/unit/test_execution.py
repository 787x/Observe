import os,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,execution as e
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
  def admin(op,code=200,**kw):
   r=c.post('/api/execution',json=dict(op=op,p=1,**kw),headers=h);assert r.status_code==code,(op,r.status_code);return r.json
  def submit(nodes,**kw):
   return admin('submit',**{**dict(action='load',nodes=nodes,samples=1,gap=1,parallel=1,retries=1,timeout=10),**kw})
  agent=admin('register',name='test');node=agent['node']
  def poll(body={},code=200):
   r=c.post('/api/agent/poll',headers={'Authorization':'Bearer '+agent['secret']},json=body)
   assert r.status_code==code
   if code==200:return r.json['job']
  def state(i):return e.q('select state from jobs where id=?',i).fetchone()[0]
  with server.app.app_context():
   submit(['ecs'],action='shell',code=400);submit(['fake'],code=403)
   submit(['ecs'],parallel=9,code=400)
   a,b=submit([node,'ecs'])['jobs'];e.schedule()
   assert state(a)=='running' and state(b)=='queued'
   lease=poll()['lease'];admin('cancel',id=a);poll(dict(lease=lease,values=[1,2,3]))
   assert state(a)=='cancelled' and not e.q('select 1 from results').fetchone()
   e.schedule();job=e.claim('ecs');e.execute(server.app,'ecs',job)
   assert state(b)=='done'
   i=submit([node])['jobs'][0];e.schedule();e.q('update jobs set deadline=1 where id=?',i);e.schedule()
   assert state(i)=='retry'
   e.q('update jobs set due=0 where id=?',i);e.schedule();lease=poll()['lease']
   poll(dict(lease=lease,values=[1,2,3]));assert state(i)=='done'
   i=submit([node],retries=0)['jobs'][0];e.schedule();lease=poll()['lease']
   poll(dict(lease=lease,values=['secret-here',2,3]));assert state(i)=='failed'
   assert 'secret-here' not in str(e.rows('select * from history'))
   i=submit([node])['jobs'][0];e.schedule()
   e.q("update jobs set action='unsafe',deadline=1 where id=?",i);e.schedule();assert state(i)=='unknown'
   admin('resolve',id=i);assert state(i)=='resolved'
   group=submit(['ecs',node])['jobs'];e.schedule()
   admin('cancel_batch',batch=e.q('select batch from jobs where id=?',group[0]).fetchone()[0])
   assert all(state(k)=='cancelled' for k in group)
   admin('remove',code=409,node=node)
   admin('pause',paused=True);submit(['ecs'],code=409)
   admin('pause',paused=False);admin('revoke',node=node);poll(code=401);admin('remove',node=node)
  print('PASS constraints, concurrency, target, cancellation, late result, retry, reconnect, redaction, unknown, pause, revoke')
