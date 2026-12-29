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
import time
def run(op,**kw):return post('execution',p=1,op=op,**kw)
def readtasks(job=''):
 r=requests.get(base+'execution?p=1'+('&job='+str(job) if job else ''),headers=h,timeout=10);r.raise_for_status();return r.json()
def submit(nodes,action,**kw):
 return run('submit',nodes=nodes,action=action,**dict(dict(timeout=25,samples=1,parallel=3,retries=1,gap=2),**kw))['jobs']
def wait(ids,states,limit=45):
 for _ in range(limit):
  jobs=[j for j in readtasks()['jobs'] if j['id'] in ids]
  if len(jobs)==len(ids) and all(j['state'] in states for j in jobs):return jobs
  time.sleep(1)
 raise AssertionError([(j['node'],j['action'],j['state'],j['reason']) for j in jobs])
try:
 nodes=readtasks()['nodes']
 ids=[n['id'] for n in nodes if n['id'] in ('ecs',*smoke.config.SSH) or n['name']==smoke.required('SMOKE_AGENT_NAME')]
 assert len(ids)==2+len(smoke.config.SSH)
 agent=next(n['id'] for n in nodes if n['name']==smoke.required('SMOKE_AGENT_NAME'))
 nas=['ssh',smoke.nas(),'sudo -n systemctl']
 subprocess.run(nas+['stop','observe-runner.service'],check=True)
 try:
  offline=submit([agent],'load',timeout=6,retries=2)
  wait(offline,['retry'],12)
 finally:subprocess.run(nas+['start','observe-runner.service'],check=True)
 print('reconnected',wait(offline,['done'])[0]['attempt'])
 batch=submit(['ecs'],'load',samples=5,gap=4)
 wait(batch,['running']);run('cancel',id=batch[0]);wait(batch,['cancelled'])
 print('cancel PASS')
 for a in ['system','load','memory','disk','traffic']:
  jobs=wait(submit(ids,a),['done','failed'])
  print(a,[(j['node'] if j['node'] in ('ecs',*smoke.config.SSH) else 'agent',j['state']) for j in jobs])
  assert all(j['state']=='done' for j in jobs)
  if a=='system':
   values={j['node']:readtasks(j['id'])['samples'][0]['values'] for j in jobs}
   assert values[agent][1]==values[smoke.required('SMOKE_AGENT_NODE')][1] and abs(values[agent][0]-values[smoke.required('SMOKE_AGENT_NODE')][0])<15
finally:post(op='logout')
