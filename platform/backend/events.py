from repository import rollback_on_error
import observe_config as cfg_env
"""Durable GitHub ingress, inbox and separately retried notification mail."""
import flask as f,os,sqlite3,time,uuid,re,json,hmac,secrets,threading,security,hashlib
from pathlib import Path
from email.message import EmailMessage

def db():
 if 'events_db' not in f.g:
  c=f.g.events_db=sqlite3.connect('events.db',isolation_level=None,timeout=6)
  c.row_factory=sqlite3.Row
 return f.g.events_db
def q(stmt,*params):return db().execute(stmt,params)
def rows(stmt,*params):return [dict(x) for x in q(stmt,*params)]
def close(error):
 if 'events_db' in f.g:f.g.events_db.close()
def occupied(p):return q('select 1 from subscriptions where p=?',p).fetchone()
def init(app, _sql, _log):
 global sql, log
 sql, log = _sql, _log
 app.teardown_appcontext(close)
 with app.app_context():
  db().executescript("""
  pragma journal_mode=wal;
  create table if not exists subscriptions(id text primary key,p integer,repo text,secret text,topics text,enabled integer,email integer);
  create table if not exists deliveries(id integer primary key autoincrement,sub text,delivery text,topic text,created integer,body blob,hash text,state text,tries integer,due integer,run integer,unique(sub,delivery));
  create index if not exists pending_events on deliveries(state,due);
  create table if not exists inbox(id integer primary key autoincrement,event integer,run integer,created integer,summary text,unique(event,run));
  create table if not exists mail(id integer primary key,state text,tries integer,due integer);
  create table if not exists audit(t integer,sub text,event integer,action text);
  create index if not exists audit_time on audit(t);
  create table if not exists pulse_pending(site text primary key,ts integer);
  create table if not exists pulse(site text primary key,received integer,ts integer,ip text);
  """)
 app.add_url_rule('/api/hooks/github/<sub>','github',github,methods=['POST'])
 app.add_url_rule('/api/events','events',admin,methods=['GET','POST'])
 app.add_url_rule('/api/heartbeat','pulse',pulse,methods=['POST'])
 if os.getenv('OBSERVE_WORKERS')=='1':
  threading.Thread(target=worker,args=(app,),daemon=True).start()
def audit(sub,event,action):
 q('insert into audit values(?,?,?,?)',int(time.time()),sub,event,action)
@rollback_on_error(lambda:db())
def github(sub):
 r=f.request
 s=q('select * from subscriptions where id=?',sub).fetchone()
 if not s or not s['enabled']:f.abort(404)
 body=r.get_data()
 sig=r.headers.get('X-Hub-Signature-256','')
 if not re.fullmatch('sha256=[a-f0-9]{64}',sig) or not hmac.compare_digest(sig[7:],hmac.digest(s['secret'].encode(),body,'sha256').hex()):f.abort(401)
 if r.mimetype!='application/json':f.abort(415)
 event=r.headers.get('X-GitHub-Event','')
 if not re.fullmatch('[a-z][a-z0-9_]{0,60}',event):f.abort(400)
 try:delivery=str(uuid.UUID(r.headers.get('X-GitHub-Delivery','')))
 except ValueError:f.abort(400)
 try:x=json.loads(body)
 except (ValueError,RecursionError):f.abort(400)
 if not isinstance(x,dict) or not isinstance(x.get('repository'),dict) or str(x['repository'].get('full_name','')).lower()!=s['repo']:f.abort(403)
 if event!='ping' and s['topics'] and event not in s['topics'].split(','):return dict(ignored=True)
 now=int(time.time());digest=hashlib.sha256(body).hexdigest()
 q('begin immediate')
 prior=q('select id,hash,topic from deliveries where sub=? and delivery=?',sub,delivery).fetchone()
 if prior:
  if prior['hash']!=digest or prior['topic']!=event:f.abort(409)
  db().commit();return dict(duplicate=True,id=prior['id'])
 if not q('select 1 from subscriptions where id=? and enabled=1 and secret=?',sub,s['secret']).fetchone():f.abort(409)
 if q('select coalesce(sum(length(body)),0) from deliveries').fetchone()[0]+len(body)>536870912:f.abort(507)
 i=q("insert into deliveries(sub,delivery,topic,created,body,hash,state,tries,due,run) values(?,?,?,?,?,?,'pending',0,?,1)",sub,delivery,event,now,body,digest,now).lastrowid
 audit(sub,i,'已验签并入队');db().commit()
 return dict(id=i),202
@rollback_on_error(lambda:db())
def admin():
 req=f.request;x=req.json if req.method=='POST' else {}
 p=x.get('p') if x else req.args.get('p',type=int)
 if type(p)!=int or not 0<p<2**63 or not sql('select 1 from projects where id=?',p).fetchone():f.abort(404)
 if req.method=='GET':
  page=req.args.get('page',1,type=int)
  if not 1<=page<=100000:f.abort(400)
  target=req.args.get('filter','')
  where=" where s.p=? and (?='' or s.id=? or (?='bad' and (d.state in ('failed','retry') or m.state in ('failed','retry'))))"
  args=(p,target,target,target)
  join=' from deliveries d join subscriptions s on s.id=d.sub left join inbox i on i.event=d.id and i.run=d.run left join mail m on m.id=i.id'
  return dict(subs=rows('select id,repo,topics,enabled,email,(select count(*) from deliveries where sub=subscriptions.id) as received from subscriptions where p=?',p),
   total=q('select count(*)'+join+where,*args).fetchone()[0],
   events=rows("""select d.id,d.sub,d.delivery,d.topic,d.created,d.state,d.tries,d.due,d.run,s.repo,i.summary,m.state as mail,m.tries as attempts,m.due as mail_due
   """+join+where+" order by d.id desc limit 100 offset ?",*args,(page-1)*100),
   logs=rows('select a.* from audit a join subscriptions s on s.id=a.sub where s.p=? order by a.rowid desc limit 80',p),
   pulse=rows('select site,ts,received from pulse') if p==1 else [])
 op=x.get('op');sub=x.get('id');out=dict(ok=True)
 q('begin immediate')
 if op=='create':
  repo=str(x.get('repo','')).lower().strip()
  if not re.fullmatch('[a-z0-9-]{1,39}/[a-z0-9_.-]{1,100}',repo):f.abort(400)
  sub=uuid.uuid4().hex;key=secrets.token_urlsafe(40)
  q("insert into subscriptions values(?,?,?,?,'',1,0)",sub,p,repo,key)
  out=dict(id=sub,secret=key)
 elif not q('select 1 from subscriptions where id=? and p=?',sub,p).fetchone():f.abort(404)
 if op in ('create','update'):
  topics=','.join(dict.fromkeys(k.strip() for k in str(x.get('topics','')).split(',') if k.strip()))
  if topics and not all(re.fullmatch('[a-z][a-z0-9_]{0,60}',k) for k in topics.split(',')):f.abort(400)
  q('update subscriptions set topics=?,email=?,enabled=? where id=?',topics,int(x.get('email') is True),int(x.get('enabled',True) is True),sub)
 elif op=='rotate':
  key=secrets.token_urlsafe(40);q('update subscriptions set secret=? where id=?',key,sub);out=dict(secret=key)
 elif op=='remove':
  if q('select 1 from deliveries where sub=?',sub).fetchone():f.abort(409)
  q('delete from subscriptions where id=?',sub)
 elif op in ('retry','replay'):
  i=x.get('event')
  d=q('select * from deliveries where sub=? and id=?',sub,i).fetchone()
  if not d:f.abort(404)
  if op=='replay':
   if d['state']!='done' or d['body'] is None or q("select 1 from mail m join inbox i on m.id=i.id where i.event=? and m.state not in ('done','failed')",i).fetchone():f.abort(409)
   q("update deliveries set state='pending',tries=0,due=0,run=run+1 where id=?",i)
  elif d['state'] in ('retry','failed'):q("update deliveries set state='pending',tries=0,due=0 where id=?",i)
  elif not q("update mail set state='pending',tries=0,due=0 where state in ('failed','retry') and id in (select id from inbox where event=? and run=?)",i,d['run']).rowcount:f.abort(409)
 else:f.abort(400)
 audit(sub,x.get('event'),op);db().commit();log('事件订阅 '+op+' #'+str(p))
 return out
def summarize(row):
 x=json.loads(row['body']);action=str(x.get('action',''))[:50]
 return ' · '.join(v for v in [row['repo'],row['topic'],action if re.fullmatch('[a-z_]+',action) else ''] if v)
def notify(r):
 m=json.loads(security.credentials('mail'))
 msg=EmailMessage();msg['Subject']='Observe · GitHub 事件'
 msg['From']=m['sender'];msg['To']=m['recipients'][0]
 msg['Message-ID']='<observe-'+str(r['id'])+'-'+r['delivery']+'@observe.local>'
 msg.set_content(r['summary']+'\n投递 ID '+r['delivery'])
 security.send_mail(m,msg)
def fail(table,r,now):
 n=r['tries']+1;state='failed' if n>=5 else 'retry'
 q('update '+table+' set state=?,tries=?,due=? where id=?',state,n,now+30*2**(n-1),r['id'])
 audit(r['sub'],r['event'],'邮件' +state if table=='mail' else '事件'+state)
def tick(now=None):
 now=now or int(time.time())
 for _ in range(20):
  q('begin immediate')
  r=q("""select d.*,d.id as event,s.repo,s.email from deliveries d join subscriptions s on d.sub=s.id
      where s.enabled=1 and d.state in ('pending','retry') and d.due<=? order by d.id limit 1""",now).fetchone()
  if not r:db().commit();break
  try:
   summary=summarize(r)
   i=q('insert into inbox(event,run,created,summary) values(?,?,?,?)',r['id'],r['run'],now,summary).lastrowid
   if r['email'] and r['topic']!='ping':q("insert into mail values(?,'pending',0,?)",i,now)
   q("update deliveries set state='done' where id=?",r['id'])
   audit(r['sub'],r['id'],'站内投递成功')
  except Exception:
   db().rollback();q('begin immediate');fail('deliveries',r,now)
  db().commit()
 q('begin immediate')
 r=q("""select m.*,i.summary,i.event,d.sub,d.delivery from mail m join inbox i on i.id=m.id join deliveries d on d.id=i.event join subscriptions s on s.id=d.sub
 where s.enabled=1 and s.email=1 and m.state in ('pending','retry','sending') and m.due<=? order by m.due limit 1""",now).fetchone()
 if r and r['state']=='sending':
  fail('mail',r,now)
  r=None
 if r:q("update mail set state='sending',due=? where id=?",now+180,r['id'])
 db().commit()
 if r:
  try:notify(r)
  except Exception:fail('mail',r,now)
  else:
   q("update mail set state='done' where id=?",r['id']);audit(r['sub'],r['event'],'邮件投递成功')
def worker(app):
 count=0
 while True:
  time.sleep(3)
  if Path('pause-events').exists():continue
  try:
   with app.app_context():
    tick()
    if count%1200==0:
     q("update deliveries set body=null where created<? and state='done' and body is not null",int(time.time())-30*86400)
     q('delete from audit where t<?',int(time.time())-90*86400)
    count+=1
  except Exception:app.logger.exception('events worker')
def pulse():
 r=f.request;auth=r.headers.get('Authorization','')
 if not auth.startswith('Bearer '):f.abort(401)
 site=json.loads(security.credentials('pulse')).get(hashlib.sha256(auth[7:].encode()).hexdigest())
 if not site:f.abort(401)
 now=int(time.time());x=r.json
 if not isinstance(x,dict) or x.get('host')!=site or type(x.get('ts'))!=int or abs(x['ts']-now)>120:f.abort(400)
 ip=security.source_ip()
 if not ip:f.abort(400)
 forward=Path('forward-pulse').is_file()
 with db():
  q('begin immediate')
  changed=q('insert into pulse values(?,?,?,?) on conflict(site) do update set received=excluded.received,ts=excluded.ts,ip=excluded.ip where excluded.ts>pulse.ts',site,now,x['ts'],ip).rowcount
  if changed:
   q('delete from pulse_pending where site=?',site)
   if forward:q('insert into pulse_pending values(?,?)',site,x['ts'])
  pending=q('select ip from pulse join pulse_pending using(site,ts) where site=? and ts=?',site,x['ts']).fetchone()
 if pending and forward:
  ip=pending['ip']
  import requests
  token=json.loads(security.credentials('hb-local'))[site]
  try:
   proof=hmac.digest(security.credentials('observe').encode(),f"hb:{site}:{x['ts']}:{ip}".encode(),'sha256').hex()
   result=requests.post(f'http://127.0.0.1:{cfg_env.HEARTBEAT}/hb',headers={'Authorization':'Bearer '+token,'X-Observe-Source':ip,'X-Observe-Proof':proof},json=dict(host=site,ts=x['ts']),timeout=4,allow_redirects=False)
   if result.status_code!=200:f.abort(503)
  except requests.RequestException:f.abort(503)
  q('delete from pulse_pending where site=? and ts=?',site,x['ts'])
 return dict(ok=True)
