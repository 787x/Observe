from repository import rollback_on_error
import observe_config as cfg_env
"""Read-only task dispatch. Only fixed action names cross the SSH/agent boundary."""
import flask as f,sqlite3,threading,subprocess,time,secrets,re,os,json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

SSH=cfg_env.SSH
ACTIONS={'system':['运行秒数','CPU 核心'],'load':['1 分钟','5 分钟','15 分钟'],'memory':['内存总计 KiB','可用 KiB','交换总量 KiB','交换剩余 KiB'],'disk':['根分区 KiB','已用 KiB','可用 KiB'],'traffic':['累计接收 B','累计发送 B']}
READ_ONLY=frozenset(ACTIONS)
def db():
 if 'tasks' not in f.g:
  c=f.g.tasks=sqlite3.connect('execution.db',isolation_level=None,timeout=6)
  c.row_factory=sqlite3.Row
 return f.g.tasks
def close(err):
 if 'tasks' in f.g:f.g.tasks.close()
def q(stmt,*args):return db().execute(stmt,args)
def rows(stmt,*args):return [dict(r) for r in q(stmt,*args)]
def now():return int(time.time())
def init(app, _sql, _log, _digest):
 global sql, log, digest
 sql, log, digest = _sql, _log, _digest
 app.teardown_appcontext(close)
 with app.app_context():
  db().executescript("""
   pragma journal_mode=wal;
   create table if not exists nodes(id text primary key,name text,kind text,enabled integer default 1,token text unique,seen integer default 0,healthy integer default 0);
   create table if not exists jobs(id integer primary key autoincrement,p integer,batch text,node text,action text,created integer,updated integer,state text,timeout integer,retries integer,parallel integer,samples integer,gap integer,attempt integer default 0,due integer default 0,deadline integer default 0,lease text,until integer default 0,reason text default '');
   create index if not exists active on jobs(state,due);
   create table if not exists results(job integer,t integer,values_json text);
   create index if not exists result_job on results(job);
   create table if not exists history(job integer,t integer,detail text);
   create table if not exists control(id integer primary key,paused integer);
   insert or ignore into control values(1,0);
  """)
  for node,name in {"ecs":"本机",**{k:k for k in SSH}}.items():
   q('insert or ignore into nodes(id,name,kind) values(?,?,?)',node,name,'local' if node=='ecs' else 'ssh')
 @app.after_request
 def end_transaction(response):
  if 'tasks' in f.g and db().in_transaction:db().rollback()
  return response
 app.add_url_rule('/api/execution','execution',admin,methods=['GET','POST'])
 app.add_url_rule('/api/agent/poll','agent_poll',poll,methods=['POST'])
 if os.getenv('OBSERVE_WORKERS')=='1':threading.Thread(target=worker,args=(app,),daemon=True).start()
def occupied(p):
 return q("select 1 from jobs where p=? and state in ('queued','running','retry')",p).fetchone()
def record(i,text):q('insert into history values(?,?,?)',i,now(),text)
def paused():return q('select paused from control').fetchone()[0]
def cancel(i):
 if not q("update jobs set state='cancelled',lease=null,updated=? where id=? and state in ('running','queued','retry')",now(),i).rowcount:f.abort(409)
 record(i,'停止派发，后续结果不再接收')
def stop_node(node):
 for r in rows("select id from jobs where node=? and state in ('running','queued','retry')",node):cancel(r['id'])
def submit(p,x):
  result={}
  ids=x.get('nodes');action=x.get('action')
  if paused():f.abort(409)
  if not isinstance(ids,list) or not 1<=len(ids)<=16 or not all(isinstance(v,str) for v in ids) or len(set(ids))!=len(ids) or not isinstance(action,str) or action not in READ_ONLY:f.abort(400)
  for k,lo,hi in [('timeout',5,300),('retries',0,3),('parallel',1,4),('samples',1,10),('gap',1,30)]:
   if type(x.get(k))!=int or not lo<=x[k]<=hi:f.abort(400)
  if (x['samples']-1)*x['gap']>=x['timeout']:f.abort(400)
  if q("select count(*) from jobs where state in ('running','queued','retry')").fetchone()[0]+len(ids)>100:f.abort(429)
  batch=secrets.token_hex(6);result['jobs']=[]
  for node in ids:
   if not q("select 1 from nodes where id=? and enabled=1 and (kind!='agent' or token is not null)",node).fetchone():f.abort(403)
   i=q("insert into jobs(p,batch,node,action,created,updated,state,timeout,retries,parallel,samples,gap) values(?,?,?,?,?,?,'queued',?,?,?,?,?)",p,batch,node,action,now(),now(),x['timeout'],x['retries'],x['parallel'],x['samples'],x['gap']).lastrowid
   record(i,'进入队列');result['jobs'].append(i)
  return result
@rollback_on_error(lambda:db())
def admin():
 req=f.request;x=req.json if req.method=='POST' else {}
 p=x.get('p') if x else req.args.get('p',type=int)
 if type(p)!=int or not 0<p<2**63 or not sql('select 1 from projects where id=?',p).fetchone():f.abort(404)
 if req.method=='GET':
  i=req.args.get('job',type=int)
  if i:
   if not q('select 1 from jobs where id=? and p=?',i,p).fetchone():f.abort(404)
   return dict(samples=[dict(t=r['t'],values=json.loads(r['values_json'])) for r in q('select * from results where job=? order by rowid',i)],history=rows('select t,detail from history where job=? order by rowid desc',i))
  page=max(1,min(100000,req.args.get('page',1,type=int)))
  return dict(paused=paused(),fields=ACTIONS,nodes=rows('select id,name,kind,enabled,seen,healthy,token is not null as issued from nodes'),total=q('select count(*) from jobs where p=?',p).fetchone()[0],jobs=rows('select id,node,batch,action,state,created,updated,timeout,retries,attempt,parallel,samples,gap,reason,(select count(*) from results where job=j.id) as finished from jobs j where p=? order by id desc limit 30 offset ?',p,(page-1)*30))
 op=x.get('op');result=dict(ok=True);node=x.get('node')
 q('begin immediate')
 if op=='submit':
  result=submit(p,x)
 elif op=='cancel_batch':
  jobs=rows("select id from jobs where batch=? and p=? and state in ('queued','running','retry')",x.get('batch'),p)
  if not jobs:f.abort(409)
  for job in jobs:cancel(job['id'])
 elif op=='resolve':
  if not q("update jobs set state='resolved',updated=? where p=? and id=? and state='unknown'",now(),p,x.get('id')).rowcount:f.abort(409)
  record(x['id'],'管理员已人工核实，未重新执行')
 elif op=='remove':
  if not q("delete from nodes where id=? and kind='agent' and token is null",node).rowcount:f.abort(409)
 elif op=='cancel':
  if not q('select 1 from jobs where p=? and id=?',p,x.get('id')).fetchone():f.abort(404)
  cancel(x['id'])
 elif op=='pause':
  q('update control set paused=?',int(x.get('paused') is True))
  if paused():
   for r in rows("select id from jobs where state='running'"):cancel(r['id'])
 elif op=='register':
  name=str(x.get('name','')).strip()
  if not 1<=len(name)<=48 or q('select 1 from nodes where name=?',name).fetchone():f.abort(400)
  node=secrets.token_hex(8);token=secrets.token_urlsafe(32)
  q("insert into nodes(id,name,kind,token) values(?,?,'agent',?)",node,name,digest(token))
  result=dict(node=node,secret=token)
 elif op in ('rotate','revoke','enable'):
  r=q('select * from nodes where id=?',node).fetchone()
  if not r:f.abort(404)
  if op=='enable':
   enabled=int(x.get('enabled') is True)
   if not enabled:stop_node(node)
   q('update nodes set enabled=? where id=?',enabled,node)
  else:
   if r['kind']!='agent':f.abort(400)
   stop_node(node)
   token=secrets.token_urlsafe(32) if op=='rotate' else None
   q('update nodes set token=?,seen=0,healthy=0 where id=?',digest(token) if token else None,node)
   if token:result['secret']=token
 else:f.abort(400)
 db().commit();log('执行中心 '+op+' #'+str(p))
 return result
def normalize(action,values):
 if not isinstance(values,list) or len(values)!=len(ACTIONS[action]):raise ValueError()
 result=[]
 for x in values:
  if type(x) not in (int,float,str) or not re.fullmatch(r'[0-9]{1,20}(?:\.[0-9]{1,6})?',str(x)):raise ValueError()
  result.append(float(x) if '.' in str(x) else int(x))
 return result
def fail(r,reason):
 state='unknown' if r['action'] not in READ_ONLY else ('retry' if r['attempt']<=r['retries'] else 'failed')
 q('update jobs set updated=?,state=?,due=?,reason=?,lease=null where id=?',now(),state,now()+min(30,3*2**max(0,r['attempt']-1)),reason,r['id'])
 record(r['id'],reason+(' · 等待重试' if state=='retry' else ' · 已停止'))
@rollback_on_error(lambda:db())
def schedule():
 q('begin immediate')
 for r in rows("select * from jobs where state='running' and (deadline<=? or (lease is not null and until<=?))",now(),now()):
  fail(r,'执行超时或节点未回报')
 if not paused():
  for r in rows("""select j.* from jobs j join nodes n on n.id=j.node where n.enabled=1 and state in ('queued','retry') and due<=? order by j.id""",now()):
   if q("select count(*) from jobs where state='running'").fetchone()[0]>=4:break
   if q("select 1 from jobs where state='running' and node=?",r['node']).fetchone():continue
   if q("select count(*) from jobs where state='running' and batch=?",r['batch']).fetchone()[0]>=r['parallel']:continue
   q("update jobs set state='running',attempt=attempt+1,deadline=?,updated=?,reason='' where id=?",now()+r['timeout'],now(),r['id'])
   record(r['id'],'第 '+str(r['attempt']+1)+' 次执行')
 db().commit()
def claim(node):
 if paused():return
 r=q("select * from jobs where node=? and state='running' and lease is null and due<=? and deadline>?",node,now(),now()).fetchone()
 if not r:return
 if r['action'] not in READ_ONLY:fail(r,'动作未开放');return
 lease=secrets.token_hex(16);timeout=min(12,r['deadline']-now())
 q('update jobs set lease=?,until=? where id=?',lease,now()+timeout+2,r['id'])
 return dict(id=r['id'],lease=lease,action=r['action'],timeout=timeout)
def complete(node,lease,values):
 r=q("select * from jobs where node=? and lease=? and state='running'",node,lease).fetchone()
 if not r:return
 if r['deadline']<=now() or r['until']<=now():fail(r,'回报超时');return
 try:v=normalize(r['action'],values)
 except ValueError:
  q('update nodes set healthy=0,seen=? where id=?',now(),node)
  fail(r,'节点不可达或输出格式不符');return
 q('update nodes set healthy=1,seen=? where id=?',now(),node)
 q('insert into results values(?,?,?)',r['id'],now(),json.dumps(v))
 n=q('select count(*) from results where job=?',r['id']).fetchone()[0]
 q('update jobs set state=?,lease=null,updated=?,due=? where id=?','done' if n>=r['samples'] else 'running',now(),now()+r['gap'],r['id'])
 record(r['id'],'已采集 '+str(n)+' / '+str(r['samples']))
@rollback_on_error(lambda:db())
def poll():
 h=f.request.headers.get('Authorization','')
 if not h.startswith('Bearer '):f.abort(401)
 x=f.request.get_json(silent=True)
 if not isinstance(x,dict):f.abort(400)
 q('begin immediate')
 r=q("select id from nodes where kind='agent' and token=? and enabled=1",digest(h[7:])).fetchone()
 if not r:f.abort(401)
 node=r['id']
 q('update nodes set seen=?,healthy=1 where id=?',now(),node)
 if isinstance(x.get('lease'),str):complete(node,x['lease'],x.get('values'))
 job=claim(node);db().commit()
 return dict(job=job)
def execute(app,node,job):
 with app.app_context():
  values=None;proc=None
  try:
   _inspect=Path(__file__).with_name('inspect.sh')
   if not _inspect.is_file():_inspect=Path(__file__).resolve().parents[2]/'helpers'/'runner'/'inspect.sh'
   if node=='ecs':cmd=['/bin/sh',str(_inspect),job['action']]
   else:
    root=os.environ['CREDENTIALS_DIRECTORY']
    cmd=['ssh','-n','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+root+'/run-hosts','-o','ConnectTimeout=5','-i',root+'/run-'+node,SSH[node],job['action']]
   proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL)
   end=time.monotonic()+job['timeout']
   while time.monotonic()<end:
    try:
     raw=proc.communicate(timeout=.3)[0]
     if proc.returncode==0 and len(raw)<512:values=raw.decode('ascii').split()
     break
    except subprocess.TimeoutExpired:
     if not q("select 1 from jobs where lease=?",job['lease']).fetchone():break
  except (OSError,UnicodeError,KeyError):pass
  finally:
   if proc and proc.poll() is None:proc.kill();proc.wait()
  q('begin immediate');complete(node,job['lease'],values);db().commit()
def report_failure(future):
 if not future.cancelled() and (error:=future.exception()):
  import logging
  logging.getLogger(__name__).error('execution failed: %s',type(error).__name__)

def worker(app):
 pool=ThreadPoolExecutor(max_workers=4)
 while True:
  try:
   with app.app_context():
    schedule()
    for node in ['ecs',*SSH]:
     q('begin immediate');job=claim(node);db().commit()
     if job:pool.submit(execute,app,node,job).add_done_callback(report_failure)
  except Exception:app.logger.exception('execution scheduler')
  time.sleep(.6)
