import observe_config as cfg_env
import flask as f, time, json, secrets, hmac, os, ssl, smtplib
from pathlib import Path
from email.message import EmailMessage
def credentials(key):
 return (Path(os.environ['CREDENTIALS_DIRECTORY'])/key).read_text().strip()
def deliver(code):
 m=json.loads(credentials('mail'))
 msg=EmailMessage()
 msg['Subject']='Observe 登录验证'
 msg['From']=m['sender'];msg['To']=m['recipients'][0]
 msg.set_content('验证码 '+code+'，5 分钟内有效。请勿转发。')
 send_mail(m,msg)
def send_mail(m,msg):
 ctx=ssl.create_default_context()
 if m['security']=='ssl':client=smtplib.SMTP_SSL(m['host'],m['port'],timeout=10,context=ctx)
 elif m['security']=='starttls':
  client=smtplib.SMTP(m['host'],m['port'],timeout=10);client.starttls(context=ctx)
 else:raise ValueError()
 with client:
  if m['username']:client.login(m['username'],m['password'])
  client.send_message(msg)
def install(ns):
 globals().update({k:ns[k] for k in ['app','db','sql','log','get','put','password','otp','rows','digest']})
 with app.app_context():
  db().executescript("""
  create table if not exists grants(client integer,project integer,primary key(client,project));
  create table if not exists trusted(id text primary key,zone text,ua text,expires int);
  create table if not exists codes(id text primary key,code text,expires int);
  """)
  for col,typ in [('zone',"text default 'private'"),('ua',"text default ''"),('trustid','text')]:
   if col not in [x[1] for x in sql('pragma table_info(sessions)')]:sql('alter table sessions add column '+col+' '+typ)
 app.add_url_rule('/api/login','login_v2',login,methods=['POST'])
 app.add_url_rule('/api/security','security',manage,methods=['POST'])
def policy(z):
 return json.loads(get('policy'+z) or '{}') or dict(method='email' if z=='public' else 'auto',hours=8,days=0,step=z=='public')
def zone():
 return 'public' if f.request.headers.get('X-Observe-Gateway')=='external' else 'private'
def throttle(event,seconds,limit):
 now=time.time()
 row=sql('select t from logs where event=? and t>? order by t desc limit 1 offset ?',event,now-seconds,limit-1).fetchone()
 if row:
  wait=max(1,int(row[0]+seconds-now)+1)
  f.abort(f.make_response((dict(wait=wait),429,{'Retry-After':str(wait)})))
def require_code(x,step=False):
 z=zone();now=int(time.time());p=policy(z);method=p['method']
 if method=='auto':method='totp' if get('totp') else 'password'
 if method=='password' and z=='private':return
 if method=='totp' and get('totp') and otp(str(x.get('code',''))):return
 if method=='email':
  cid=digest(z+('step'+f.g.sid if step else 'login')+str(x.get('challenge','')))
  if sql('delete from codes where id=? and code=? and expires>?',cid,digest(str(x.get('code',''))),now).rowcount:return
  if not x.get('code'):
   throttle('发送验证码',300,4)
   code=str(secrets.randbelow(90000000)+10000000)
   key=secrets.token_urlsafe(24)
   cid=digest(z+('step'+f.g.sid if step else 'login')+key)
   log('发送验证码')
   try:deliver(code)
   except Exception:f.abort(503)
   sql('delete from codes where expires<=?',now)
   sql('insert into codes values(?,?,?)',cid,digest(code),now+300)
   f.abort(f.jsonify(challenge=key))
 if not x.get('code'):f.abort(f.jsonify(totp=True))
 log('登录失败');f.abort(400)
def verify(x):
 throttle('登录失败',180,10)
 if not hmac.compare_digest(password().encode(),str(x.get('password','')).encode()):
  log('登录失败');f.abort(400)
def login():
 x=f.request.json;verify(x);z=zone();p=policy(z);now=int(time.time())
 ua=f.request.user_agent.string[:180];tid=digest(str(x.get('trusted','')))
 valid=p['days'] and sql('select 1 from trusted where id=? and zone=? and expires>? and ua=?',tid,z,now,ua).fetchone()
 if not valid:require_code(x)
 key=secrets.token_urlsafe(32);out=dict(token=key)
 if not valid:
  tid=None
  if x.get('remember') and p['days']:
   out['trusted']=secrets.token_urlsafe(36);tid=digest(out['trusted'])
   sql('insert into trusted values(?,?,?,?)',tid,z,ua,now+86400*p['days'])
 sql('delete from sessions where until<=?',now)
 sql('insert into sessions values(?,?,?,?,?)',digest(key),now+3600*p['hours'],z,ua,tid)
 log('管理员登录 · '+z);return out
def gate():
 if zone()=='public' and (not cfg_env.PUBLIC or f.request.headers.get('Origin')!=cfg_env.PUBLIC) and f.request.method=='POST':f.abort(403)
 if zone()=='private' and f.request.headers.get('Origin')==cfg_env.PUBLIC:f.abort(403)
def sensitive():
 r=f.request
 if r.method!='POST':return
 op=r.json.get('op')
 if r.path=='/api/business' and op=='list':return
 if r.path=='/api/security' and op=='verify':return
 if r.path=='/api/action' and op in ('logout','layout'):return
 if r.path=='/api/home' and op in ('save_views','save_shortcuts'):return
 if r.path=='/api/prefs' and op in ('save','reset','export','import'):return
 if policy(zone())['step'] or r.path=='/api/security' or op=='enroll':
  if int(get('recent'+f.g.sid) or 0)<time.time()-300:f.abort(428)
def manage():
 x=f.request.json;op=x.get('op')
 if op=='verify':
  verify(x);require_code(x,True);put('recent'+f.g.sid,str(int(time.time())));return dict(ok=True)
 if op=='policy':
  z=x['zone'];p=x['policy']
  if z not in ('public','private') or p['method'] not in (['email','totp'] if z=='public' else ['auto','email','totp']):f.abort(400)
  if p['method']=='totp' and not get('totp'):f.abort(400)
  if not 1<=int(p['hours'])<=720 or not 0<=int(p['days'])<=30:f.abort(400)
  put('policy'+z,json.dumps(dict(hours=int(p['hours']),days=int(p['days']),method=p['method'],step=bool(p['step']))))
  sql('delete from trusted where zone=?',z);sql('delete from sessions where zone=?',z)
 elif op=='end':sql('delete from sessions where id=?',(x['id']))
 elif op=='forget':
  sql('delete from trusted where id=?',x['id']);sql('delete from sessions where trustid=?',x['id'])
 elif op in ['share','unshare']:
  i=x['id'];p=x['project']
  if not sql('select 1 from clients c,projects p where c.id=? and p.id=? and p.id<>c.p and c.scope=?',i,p,'status').fetchone():f.abort(400)
  if op=='share':sql('insert or ignore into grants values(?,?)',i,p)
  else:sql('delete from grants where client=? and project=?',i,p)
 else:f.abort(400)
 log('安全设置 · '+op);return dict(ok=True)
def info():
 return dict(zone=zone(),policies={z:policy(z) for z in ['public','private']},current=f.g.sid,sessions=rows('select id,ua,zone,until from sessions where until>?',time.time()),trusted=rows('select * from trusted where expires>?',time.time()),grants=rows('select * from grants'))
