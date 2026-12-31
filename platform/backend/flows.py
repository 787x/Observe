from repository import rollback_on_error
import observe_config as cfg_env
"""Versioned workflows. Jobs, decisions, checkpoints and outbox share execution.db."""
import ast,json,operator,math,threading,time,os,re,hashlib,sys
from pathlib import Path
import flask as f, requests
_numeric_dir=Path(__file__).resolve().parents[2]/'helpers'/'numeric'
if _numeric_dir.is_dir() and str(_numeric_dir) not in sys.path:sys.path.insert(0,str(_numeric_dir))
import execution as ex,events,access,runtime,numeric
from werkzeug.exceptions import HTTPException
from execution import db,q,rows,now

TARGETS={'heartbeat':f'http://127.0.0.1:{cfg_env.HEARTBEAT}/health','console':(cfg_env.PUBLIC or cfg_env.LOCAL)+'/'}
OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,ast.Mod:operator.mod}
COMPARE={'gt':operator.gt,'lt':operator.lt,'eq':operator.eq,'ge':operator.ge,'le':operator.le}
TERMINAL=('done','failed','denied','cancelled','rolled_back','blocked')
def calc(text,value,check=False):
 if not isinstance(text,str) or not 1<=len(text)<=160:raise ValueError()
 tree=ast.parse(text,mode='eval')
 if len(list(ast.walk(tree)))>48:raise ValueError()
 def visit(n):
  if isinstance(n,ast.Constant) and type(n.value) in (int,float):return float(n.value)
  if isinstance(n,ast.Name) and n.id=='x':return float(value)
  if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub):return -visit(n.operand)
  if isinstance(n,ast.BinOp) and type(n.op) in OPS:
   a,b=visit(n.left),visit(n.right)
   return 1 if check else OPS[type(n.op)](a,b)
  raise ValueError()
 result=visit(tree.body)
 if not math.isfinite(result) or abs(result)>1e25:raise ValueError()
 return result
def init(app, _sql, _log):
 global sql, log
 sql, log = _sql, _log
 with app.app_context():
  db().executescript("""
  create table if not exists workflows(id integer primary key autoincrement,p integer,name text,version integer default 0,enabled integer default 0,due integer default 0,cursor integer default 0,unique(p,name));
  create table if not exists versions(flow integer,v integer,config text,t integer,primary key(flow,v));
  create table if not exists runs(id integer primary key autoincrement,flow integer,v integer,actor text,source text,created integer,state text,pc integer default 0,value real default 0,job integer,previous text,unique(flow,source));
  create index if not exists active_runs on runs(state,id);
  create table if not exists traces(run integer,t integer,step integer,note text);
  create table if not exists messages(run integer,step integer,t integer,body text,primary key(run,step));
  create table if not exists flow_settings(id integer primary key,bypass integer);
  insert or ignore into flow_settings values(1,0);
  create table if not exists slots(flow integer primary key,tag text,owner integer);
  """)
  runtime.init(app,os.getenv('OBSERVE_WORKERS')=='1')
 app.add_url_rule('/api/flows','flows',admin,methods=['GET','POST'])
 app.add_url_rule('/api/v1/<int:p>/flows/<int:i>/run','trigger_flow',trigger,methods=['POST'])
 if os.getenv('OBSERVE_WORKERS')=='1':threading.Thread(target=worker,args=(app,),daemon=True).start()
def occupied(p):return q('select 1 from workflows where p=?',p).fetchone()
def config(i,v):
 # Published versions are immutable. Resolve live grants when reading a version,
 # including when restoring it, so deleted clients cannot reappear.
 cfg=json.loads(q('select config from versions where flow=? and v=?',i,v).fetchone()[0])
 grants=cfg['grants']
 if any(actor.startswith('app:') for actor in grants):
  project=q('select p from workflows where id=?',i).fetchone()[0]
  clients={'app:'+str(row[0]) for row in sql('select id from clients where p=?',project)}
  cfg['grants']={actor:caps for actor,caps in grants.items() if actor=='trigger' or actor in clients}
 return cfg
def bypass():return q('select bypass from flow_settings').fetchone()[0]
def cap(s):
 k=s['kind']
 if k=='check':return k+':'+s['node']+':'+s['action']
 if k=='http':return k+':'+s['target']
 return k
def validate(p,c):
 if not isinstance(c,dict) or not isinstance(c.get('steps'),list) or not 1<=len(c['steps'])<=30:raise ValueError()
 mode=c.get('mode')
 if mode not in ('manual','timer','event'):raise ValueError()
 if mode=='timer' and (type(c.get('minutes'))!=int or not 1<=c['minutes']<=43200):raise ValueError()
 if mode=='event':
  if not events.q('select 1 from subscriptions where id=? and p=?',c['sub'],p).fetchone():raise ValueError()
  if not re.fullmatch('[a-z][a-z0-9_]{0,60}',c['topic']):raise ValueError()
 for j,s in enumerate(c['steps']):
  if not isinstance(s,dict):raise ValueError()
  k=s['kind']
  if k=='check':
   if s['action'] not in ex.READ_ONLY or not q('select 1 from nodes where id=?',s['node']).fetchone():raise ValueError()
   if type(s['field'])!=int or not 0<=s['field']<len(ex.ACTIONS[s['action']]):raise ValueError()
  elif k=='http':
   if s['target'] not in TARGETS:raise ValueError()
  elif k in ('script','deploy'):
   numeric.validate(s['source'])
   if k=='deploy':
    if j==0 or c['steps'][j-1]['kind']!='approval' or any(t['kind']=='condition' and t.get('otherwise')==j+1 for t in c['steps']):raise ValueError()
    if any(type(s.get(key)) not in (float,int) or not math.isfinite(s[key]) or abs(s[key])>1e25 for key in ['probe','expected']):raise ValueError()
  elif k=='python':calc(s['expr'],0,True)
  elif k=='condition':
   if s['op'] not in COMPARE or type(s['limit']) not in (float,int) or not math.isfinite(s['limit']):raise ValueError()
   if type(s['otherwise'])!=int or s['otherwise'] not in [-1,0] and not j+2<=s['otherwise']<=len(c['steps']):raise ValueError()
  elif k in ('notify','release','approval'):
   if not isinstance(s['text'],str) or not 1<=len(s['text'].strip())<=160:raise ValueError()
  else:raise ValueError()
 if sum(s['kind'] in ('release','deploy') for s in c['steps'])>1:raise ValueError()
 if not isinstance(c.get('grants'),dict):raise ValueError()
 for actor,allowed in c['grants'].items():
  if actor!='trigger':
   if not re.fullmatch('app:[0-9]{1,16}',actor) or not sql('select 1 from clients where id=? and p=?',actor[4:],p).fetchone():raise ValueError()
  if not isinstance(allowed,list) or not set(allowed)<={cap(s) for s in c['steps']}:raise ValueError()
def authorize(c,actor,p):
 if actor=='admin':return True
 if actor.startswith('app:') and not sql('select 1 from clients where id=? and p=? and digest is not null',actor[4:],p).fetchone():return False
 return {cap(s) for s in c['steps']}<=set(c['grants'].get(actor,[]))
def trace(r,note):q('insert into traces values(?,?,?,?)',r['id'],now(),r['pc'],note)
def start(w,actor,source):
 if not w['enabled'] or ex.paused():f.abort(409)
 cfg=config(w['id'],w['version'])
 if not authorize(cfg,actor,w['p']):f.abort(403)
 prior=q('select id from runs where flow=? and source=?',w['id'],source).fetchone()
 if prior:return dict(id=prior[0],duplicate=True)
 if q("select count(*) from runs where state in ('ready','job','approval')").fetchone()[0]>=100:f.abort(429)
 i=q("insert into runs(flow,v,actor,source,created,state) values(?,?,?,?,?,'ready')",w['id'],w['version'],actor,source,now()).lastrowid
 trace(dict(id=i,pc=0),'启动 · '+actor)
 return dict(id=i)
@rollback_on_error(lambda:db())
def trigger(p,i):
 client=access.identify()
 if client['p']!=p or f.g.kind not in ('key','hmac'):f.abort(403)
 key=f.request.headers.get('Idempotency-Key','')
 if not re.fullmatch('[A-Za-z0-9_-]{8,96}',key):f.abort(400)
 q('begin immediate')
 w=q('select * from workflows where p=? and id=?',p,i).fetchone()
 if not w:f.abort(404)
 actor='app:'+str(client['id'])
 result=start(w,actor,actor+':'+hashlib.sha256(key.encode()).hexdigest())
 db().commit();return result,202
def finish(r,state,note):
 if r['job']:
  j=q('select state from jobs where id=?',r['job']).fetchone()
  if j and j[0] in ('queued','retry','running'):ex.cancel(r['job'])
 if runtime.settle(r,state=='done'):
  trace(r,'已回滚计算服务至上一个版本');state='rolled_back'
 if r['previous'] is not None and state!='done':
  if q('update slots set tag=?,owner=null where flow=? and owner=?',r['previous'],r['flow'],r['id']).rowcount:
   trace(r,'已回滚测试版本标记');state='rolled_back'
 q('update slots set owner=null where flow=? and owner=?',r['flow'],r['id'])
 q('update runs set state=? where id=?',state,r['id']);trace(r,note)
@rollback_on_error(lambda:db())
def admin():
 req=f.request;x=req.json if req.method=='POST' else {}
 p=x.get('p') if req.method=='POST' else req.args.get('p',type=int)
 if type(p)!=int or not 0<p<2**63 or not sql('select 1 from projects where id=?',p).fetchone():f.abort(404)
 if req.method=='GET':
  rid=req.args.get('run',type=int)
  if rid:
   r=q('select r.* from runs r join workflows w on w.id=r.flow where r.id=? and w.p=?',rid,p).fetchone()
   if not r:f.abort(404)
   return dict(steps=config(r['flow'],r['v'])['steps'],logs=rows('select * from traces where run=? order by rowid',rid))
  flows=rows('select w.*,s.tag,d.active,d.prior,d.owner from workflows w left join slots s on s.flow=w.id left join services d on d.flow=w.id where w.p=?',p)
  for w in flows:
   w['config']=config(w['id'],w['version'])
   w['has_runs']=bool(q('select 1 from runs where flow=?',w['id']).fetchone())
  return dict(flows=flows,bypass=bypass(),paused=ex.paused(),fields=ex.ACTIONS,nodes=rows('select id,name from nodes where enabled=1'),subs=events.rows('select id,repo from subscriptions where p=?',p),
   runs=rows("""select r.*,w.name from runs r join workflows w on w.id=r.flow where w.p=? order by (r.state='approval') desc,r.id desc limit 100""",p),
   messages=rows('select m.*,w.name from messages m join runs r on m.run=r.id join workflows w on w.id=r.flow where w.p=? order by m.rowid desc limit 40',p))
 op=x.get('op');i=x.get('id');out=dict(ok=True)
 q('begin immediate')
 w=q('select * from workflows where id=? and p=?',i,p).fetchone()
 if op=='bypass':
  q('update flow_settings set bypass=?',int(x.get('enabled') is True))
 elif op in ('save','restore'):
  if i and not w:f.abort(404)
  if w and w['version']!=x.get('version'):f.abort(409)
  if op=='restore':
   if not w or w['version']<2:f.abort(409)
   cfg=config(i,w['version']-1);name=w['name']
  else:cfg=x.get('config');name=str(x.get('name','')).strip()
  if not 1<=len(name)<=60:f.abort(400)
  try:validate(p,cfg)
  except (TypeError,KeyError,ValueError,OverflowError,SyntaxError,RecursionError):f.abort(400)
  if q('select 1 from workflows where p=? and name=? and id!=?',p,name,i or 0).fetchone():f.abort(409)
  if not w:i=q('insert into workflows(p,name) values(?,?)',p,name).lastrowid
  else:stop(i)
  v=w['version']+1 if w else 1
  q('insert into versions values(?,?,?,?)',i,v,json.dumps(cfg),now())
  q('update workflows set version=?,name=?,enabled=0 where id=?',v,name,i)
  out=dict(id=i,version=v)
 elif not w:f.abort(404)
 elif op=='enable':
  on=x.get('enabled') is True
  cfg=config(i,w['version'])
  if on and cfg['mode']=='event' and not events.q('select 1 from subscriptions where id=? and p=? and enabled=1',cfg['sub'],p).fetchone():f.abort(409)
  if on and cfg['mode']!='manual' and not authorize(cfg,'trigger',p):f.abort(403)
  if not on:stop(i)
  q('update workflows set enabled=?,due=?,cursor=? where id=?',int(on),now()+60*(cfg['minutes'] if cfg['mode']=='timer' else 1),events.q('select coalesce(max(id),0) from inbox').fetchone()[0],i)
 elif op=='run':out=start(w,'admin','manual:'+ex.secrets.token_hex(12))
 elif op in ('approve','deny','cancel'):
  r=q('select * from runs where flow=? and id=?',i,x.get('run')).fetchone()
  if not r or r['state'] in TERMINAL or (op!='cancel' and r['state']!='approval'):f.abort(409)
  if op=='approve':
   q("update runs set pc=pc+1,state='ready' where id=?",r['id']);trace(r,'管理员批准')
  else:finish(r,'denied' if op=='deny' else 'cancelled','管理员拒绝或取消')
 elif op=='revert_service':runtime.revert(i)
 elif op=='offline':
  if not q('update services set prior=active,active=null where flow=? and owner is null and active is not null',i).rowcount:f.abort(409)
 elif op=='remove':
  if w['enabled'] or q('select 1 from runs where flow=?',i).fetchone():f.abort(409)
  q('delete from versions where flow=?',i);q('delete from workflows where id=?',i)
 else:f.abort(400)
 db().commit();log('工作流 '+op+' #'+str(i or p))
 return out
def stop(i):
 for r in rows("select * from runs where flow=? and state in ('job','ready','approval')",i):finish(r,'cancelled','流程停用或发布新版本')
def schedule():
 q('begin immediate')
 for r in rows('select r.* from runs r join services d on d.owner=r.id where d.updated<?',now()-300):finish(r,'failed','发布未在 5 分钟内完成')

 if ex.paused():db().commit();return
 capacity=100-q("select count(*) from runs where state in ('ready','job','approval')").fetchone()[0]
 for w in rows('select * from workflows where enabled=1'):
  if capacity<=0:break
  q('savepoint schedule_one')
  try:
   capacity=schedule_one(w,capacity)
  except Exception as exc:
   q('rollback to schedule_one')
   f.current_app.logger.error('workflow trigger %s: %s',w['id'],type(exc).__name__)
  finally:q('release schedule_one')
 db().commit()

def schedule_one(w,capacity):
 c=config(w['id'],w['version'])
 if c['mode']=='timer' and w['due']<=now():
  try:
   start(w,'trigger','timer:'+str(w['due']))
   capacity-=1
  except HTTPException as e:
   if e.code==429:return 0
  q('update workflows set due=? where id=?',now()+c['minutes']*60,w['id'])
 elif c['mode']=='event':
  for item in events.rows("""select i.id from inbox i join deliveries d on d.id=i.event join subscriptions s on s.id=d.sub where s.p=? and s.enabled=1 and d.sub=? and d.topic=? and i.id>? order by i.id limit 10""",w['p'],c['sub'],c['topic'],w['cursor']):
   if capacity<=0:break
   try:
    start(w,'trigger','inbox:'+str(item['id']))
    capacity-=1
   except HTTPException as e:
    if e.code==429:capacity=0;break
   q('update workflows set cursor=? where id=?',item['id'],w['id'])
 return capacity
def health(target):
 with requests.get(TARGETS[target],timeout=3,allow_redirects=False,stream=True) as r:return r.status_code
def advance(rid):
 q('begin immediate')
 r=q("""select r.*,w.p from runs r join workflows w on w.id=r.flow where r.id=? and r.state in ('ready','job') and w.enabled=1""",rid).fetchone()
 if not r or ex.paused():db().commit();return
 c=config(r['flow'],r['v']);pc=r['pc'];v=r['value']
 if not authorize(c,r['actor'],r['p']):finish(r,'blocked','调用方授权已失效')
 elif pc>=len(c['steps']):finish(r,'done','流程完成')
 else:
  s=c['steps'][pc];k=s['kind'];n=pc+1
  try:
   if k=='check':
    if not r['job']:
     i=ex.submit(r['p'],dict(nodes=[s['node']],action=s['action'],samples=1,timeout=30,parallel=1,gap=1,retries=1))['jobs'][0]
     q("update runs set job=?,state='job' where id=?",i,rid);trace(r,'派发任务 #'+str(i));db().commit();return
    state=q('select state from jobs where id=?',r['job']).fetchone()[0]
    if state in ('running','queued','retry'):db().commit();return
    if state!='done':raise ValueError()
    v=json.loads(q('select values_json from results where job=?',r['job']).fetchone()[0])[s['field']]
   elif k=='approval' and not bypass():
    q("update runs set state='approval' where id=?",rid);trace(r,'等待审批');db().commit();return
   elif k=='condition':
    if not COMPARE[s['op']](v,s['limit']):
     if s['otherwise']==-1:raise ValueError()
     n=s['otherwise']-1 if s['otherwise'] else len(c['steps'])
   elif k in ('script','deploy'):
    if k=='deploy':
     owner=q('select owner from services where flow=?',r['flow']).fetchone()
     if not owner or owner[0]!=rid:
      runtime.deploy(r,s);trace(r,'切换计算服务，等待 HTTP 验收')
    db().commit()
    v=runtime.probe(r['flow'],r['v']) if k=='deploy' else runtime.calculate(s['source'],v)
    q('begin immediate')
    if not q("select 1 from runs where id=? and state='ready' and pc=?",rid,pc).fetchone():db().commit();return
   elif k=='python':v=calc(s['expr'],v)
   elif k=='http':
    db().commit();v=health(s['target']);q('begin immediate')
    if not q("select 1 from runs where id=? and state='ready' and pc=?",rid,pc).fetchone():db().commit();return
    if not 200<=v<300:raise ValueError()
   elif k=='release':
    prior=q('select tag,owner from slots where flow=?',r['flow']).fetchone()
    if prior and prior['owner']:raise ValueError()
    q('update runs set previous=? where id=?',prior['tag'] if prior else '',rid)
    q('insert or replace into slots values(?,?,?)',r['flow'],s['text'],rid)
   elif k=='notify':q('insert into messages values(?,?,?,?)',rid,pc,now(),s['text'].replace('{x}',str(v)))
   q("update runs set state='ready',pc=?,value=?,job=null where id=?",n,v,rid)
   label={'script':'脚本输出','deploy':'服务健康检查通过','check':'节点结果','python':'表达式结果','condition':'条件分支 → 第 '+str(n+1)+' 步' if n<len(c['steps']) else '条件分支 → 结束','approval':'按全局设置跳过审批','release':'已写入测试标记','notify':'已生成站内通知','http':'HTTP 状态码'}[k]
   trace(r,label+' · '+str(v))
  except Exception:
   if not db().in_transaction:q('begin immediate')
   if q("select 1 from runs where id=? and state in ('ready','job')",rid).fetchone():finish(r,'failed','步骤失败 · '+k)
 db().commit()
def worker(app):
 while True:
  time.sleep(1)
  try:
   with app.app_context():
    try:schedule()
    except Exception:
     db().rollback();app.logger.exception("workflow trigger")
    for r in rows("select id from runs where state in ('ready','job') order by id limit 100"):
     try:advance(r['id'])
     except Exception as exc:
      db().rollback()
      app.logger.error('workflow %s: %s',r['id'],type(exc).__name__)
  except Exception:app.logger.exception('workflow worker')
