import sys,re,repository
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as cfg_env
import flask as f,sqlite3,os,time,secrets,hashlib,json,requests,pyotp,io,qrcode
if cfg_env.env.get('OBSERVE_PLATFORM_DATA_DIR'):
 path=Path(cfg_env.env['OBSERVE_PLATFORM_DATA_DIR'])
 path.mkdir(parents=True,exist_ok=True)
 os.chdir(path)
class Request(f.Request):
 @property
 def max_content_length(self):
  if self.endpoint=='github':return 2097152
  if self.endpoint=='ai_generate':return 262144
  return 8388608 if self.endpoint=='files' else 32768
_dist_dir=Path(__file__).resolve().parent/'dist'
if not _dist_dir.is_dir():_dist_dir=Path(__file__).resolve().parent.parent/'frontend'/'dist'
app=f.Flask(__name__,static_folder=str(_dist_dir/'assets'),static_url_path='/assets')
app.request_class=Request
def db():
 if 'db' not in f.g:
  f.g.db=repository.connect('platform.db')
 return f.g.db
@app.teardown_appcontext
def close(err):
 if 'db' in f.g:
  if f.g.db.in_transaction:f.g.db.rollback()
  f.g.db.close()
def sql(q,*args):return db().execute(q,args)
with app.app_context():
 db().executescript("""
 pragma journal_mode=wal;
 create table if not exists prefs(k text primary key,v text);
 create table if not exists sessions(id text primary key,until integer);
 create table if not exists logs(t integer,event text);
 create table if not exists projects(id integer primary key autoincrement,name text unique);
 create table if not exists clients(id integer primary key autoincrement,p integer,name text,scope text,digest text unique,unique(p,name));
 insert or ignore into projects values(1,'基础设施');
 """)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def get(k):
 r=sql('select v from prefs where k=?',k).fetchone()
 return r[0] if r else ''
def put(k,v):sql('insert or replace into prefs values(?,?)',k,v)
def log(e):sql('insert into logs values(?,?)',int(time.time()),e)
def rows(q,*args):return [dict(r) for r in sql(q,*args)]
def password():return Path(os.environ['CREDENTIALS_DIRECTORY']+'/observe').read_text().strip()
def otp(code):
 secret=get('totp')
 if not secret:return True
 t=int(time.time())//30
 if pyotp.TOTP(secret).verify(code) and sql("update prefs set v=? where k='last' and cast(v as integer)<?",str(t),t).rowcount:return True
 return sql("delete from prefs where k=?",'recover-'+digest(code)).rowcount==1
import security
security.install(app, db, sql, log, get, put, password, otp, rows, digest)
@app.after_request
def headers(r):
 if r.status_code==429:r.headers.setdefault('Retry-After','60')
 r.headers.update({'Cache-Control':'no-store','X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; connect-src 'self'; worker-src 'self'; script-src 'self'; script-src-attr 'none'; base-uri 'none'; object-src 'none'; form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})
 if f.request.path=='/shortcut-probe.js':
  schemes='https:' if security.zone()=='public' else 'https: http:'
  r.headers['Content-Security-Policy']="default-src 'none'; connect-src "+schemes
 return r
@app.before_request
def check():
 r=f.request
 if r.endpoint in ('oauth','data_rows','files','github','pulse','agent_poll','trigger_flow','mcp'):return
 security.gate()
 if r.method=='POST':
  if not r.is_json or r.headers.get('Origin') not in cfg_env.ORIGINS:f.abort(403)
  if not isinstance(r.json,dict):f.abort(400)
 if r.endpoint=='query':return
 if not r.path.startswith('/api/') or r.path in ['/api/login','/api/v1/status','/api/auth/methods','/api/passkey/login/begin','/api/passkey/login/complete']:return
 f.g.sid=digest(security.session_key())
 if not sql('select 1 from sessions where id=? and until>? and zone=?',f.g.sid,time.time(),security.zone()).fetchone():f.abort(401)
 security.sensitive()
 if r.method=='POST':validate_fields(r.endpoint,r.json)

# Only numeric identifiers go through this check. Device, AI and object IDs
# have their own string formats.
ID_FIELDS={
 'access':('id','route'), 'manage':('id','p','version'),
 'flows':('id','p','run','version'), 'mcp_admin':('id','p','version'),
 'events':('p','event'), 'business':('p','c'), 'execution':('p',),
}
def valid_id(value):
 return type(value) in (int,str) and bool(re.fullmatch('[0-9]{1,19}',str(value))) and 0<int(value)<2**63

def validate_fields(endpoint,x):
 for key in ID_FIELDS.get(endpoint,()):
  if key in x and x[key] is not None and not valid_id(x[key]):f.abort(400)
 if endpoint=='execution':
  for key in ('batch','node'):
   if key in x and not isinstance(x[key],str):f.abort(400)
 if endpoint=='manage' and 'clients' in x:
  if not isinstance(x['clients'],list) or not all(map(valid_id,x['clients'])):f.abort(400)
 if endpoint=='execution' and x.get('op') in ('cancel','resolve') and not valid_id(x.get('id')):f.abort(400)
 if endpoint=='business' and x.get('op') in ('edit','delete') and not valid_id(x.get('id')):f.abort(400)
 if endpoint=='events' and 'id' in x and not isinstance(x['id'],str):f.abort(400)
 if endpoint in ('ai_config','ai_test','ai_models'):
  for key in ('model','provider','base_url','protocol','auth_mode','api_key','id'):
   if key in x and not isinstance(x[key],str):f.abort(400)
  if len(x.get('model','').strip())>128:f.abort(400)

@app.get('/')
def homepage():return f.send_file(_dist_dir/'index.html')
@app.get('/<filename>')
def classic_asset(filename):
 if filename not in {'classic.css','theme.js','monitor.js','nacl.js','share.html','share.js','shortcut-probe.js'}:f.abort(404)
 return f.send_from_directory(_dist_dir,filename)

@app.route('/api/monitor/<path_name>',methods=['GET','POST'])
def monitor(path_name):
 methods={'GET':{'data','report','settings'},'POST':{'devices','settings','mac-names'}}
 if path_name not in methods.get(f.request.method,set()):f.abort(404)
 base=f'http://127.0.0.1:{cfg_env.ADMIN}'
 try:
  r=requests.request(f.request.method,base+'/'+path_name,auth=('admin',password()),
    headers={'Origin':base,'Content-Type':'application/json'},data=f.request.get_data(),timeout=26,allow_redirects=False)
 except requests.RequestException:f.abort(503)
 if f.request.method=='POST':log('监控管理 '+path_name+' · '+str(r.status_code))
 return f.Response(r.content,status=r.status_code,mimetype='text/plain' if path_name=='report' else 'application/json')

def data():
 try:
  r=requests.get(f'http://127.0.0.1:{cfg_env.COLLECTOR}/data',auth=('admin',password()),timeout=6);r.raise_for_status();return r.json()
 except requests.RequestException:f.abort(503)
@app.get('/api/dashboard')
def dashboard():
 a=data()
 try:
  history=json.loads(Path('/run/observe-history/history.json').read_text())
  if time.time()-history['time']<180:
   for k,l in a['links'].items():l['history']=history['links'].get(k,{})
 except (OSError,ValueError,KeyError):pass
 return dict(traffic=a['traffic'],aliases=a['mac_names'],limits=a['limits'],security=security.info(),data=a['data'],events=a['events'][:8],links=a['links'],projects=rows('select * from projects'),clients=rows('select id,p,name,scope,digest is not null as active from clients'),logs=rows('select * from logs order by rowid desc limit 20'),layout=json.loads(get('layout') or 'null'),otp=bool(get('totp')))
@app.get('/api/v1/status')
def status():
 return endpoints.query(f.request.args.get('project',type=int),None)
@app.post('/api/action')
@repository.rollback_on_error(db)
def action():
 x=f.request.json;op=x.get('op');name=str(x.get('name','')).strip();i=x.get('id')
 if op in ('issue','client','revoke','remove','remove_preview','drop'):
  if not valid_id(i):f.abort(400)
  i=int(i)
 if op=='layout' and 'value' not in x:f.abort(400)
 if op=='confirm' and not isinstance(x.get('code'),str):f.abort(400)
 if op in ['project','client'] and not 1<=len(name)<=48:f.abort(400)
 try:
  if op=='logout':
   security.logout(x.get('forget_device',False))
  elif op=='layout':put('layout',json.dumps(x['value']))
  elif op=='project':sql('insert into projects(name) values(?)',name)
  elif op=='client':
   if not sql('select 1 from projects where id=?',i).fetchone():f.abort(404)
   sql('insert into clients(p,name,scope) values(?,?,?)',i,name,'status' if x.get('status') else 'none')
  elif op=='issue':
   token=secrets.token_urlsafe(32)
   if not sql('update clients set digest=? where id=?',digest(token),i).rowcount:f.abort(404)
   log('签发应用密钥 #'+str(int(i)));return dict(secret=token)
  elif op=='revoke':sql('update clients set digest=null where id=?',i)
  elif op=='remove_preview':
   if not sql('select 1 from clients where id=? and digest is null',i).fetchone():f.abort(409)
   return dict(files=business.q('select count(*) from objects where c=?',i).fetchone()[0])
  elif op=='remove':
   db().execute('begin immediate')
   sql('delete from grants where client=? and exists(select 1 from clients where id=? and digest is null)',i,i)
   if sql('delete from clients where id=? and digest is null',i).rowcount:
    for table in ['permissions','tokens','signing']:sql('delete from '+table+' where c=?',i)
    business.objects.remove_owner(i)
    sql('delete from nonces where k like ?',str(i)+':%')
    for row in rows('select id,grants from instances'):
     grants=json.loads(row['grants'])
     if grants.pop(str(i),None) is not None:sql('update instances set grants=?,version=version+1 where id=?',json.dumps(grants),row['id'])
    for row in rows('select id,clients from routes'):
     ids=json.loads(row['clients'])
     if i in ids:sql('update routes set clients=? where id=?',json.dumps([v for v in ids if v!=i]),row['id'])
   db().commit()
  elif op=='drop':
   if sql('select 1 from instances where p=?',i).fetchone() or business.occupied(i) or events.occupied(i) or execution.occupied(i) or flows.occupied(i):f.abort(409)
   if sql('select 1 from routes where p=?',i).fetchone():f.abort(409)
   if not sql('delete from projects where id=? and id<>1 and not exists(select 1 from clients where p=?)',i,i).rowcount:f.abort(409)
   sql('delete from grants where project=?',i)
  elif op=='enroll' and not get('totp'):
   import base64
   s=pyotp.random_base32();put('pending'+f.g.sid,s);buf=io.BytesIO()
   qrcode.make(pyotp.TOTP(s).provisioning_uri('admin',issuer_name='Observe V2')).save(buf,format='PNG')
   return dict(qr='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode(),seed=s)
  elif op=='confirm' and not get('totp'):
   s=get('pending'+f.g.sid)
   if not s or not pyotp.TOTP(s).verify(x['code']):f.abort(400)
   db().execute('begin immediate')
   if get('totp'):f.abort(409)
   put('totp',s);put('last',str(int(time.time())//30))
   codes=[secrets.token_hex(8) for _ in range(6)]
   for code in codes:put('recover-'+digest(code),'1')
   sql("delete from prefs where k like 'pending%'");sql('delete from sessions where id<>?',f.g.sid);log('启用动态验证码');db().commit()
   return dict(secret='恢复码（每个仅用一次）\n'+'\n'.join(codes))
  else:f.abort(400)
 except sqlite3.IntegrityError:f.abort(409)
 log(dict(logout='退出登录',project='创建项目',client='添加应用',layout='更新布局',revoke='撤销密钥',remove='删除应用',drop='删除项目')[op])
 return dict(ok=True)

import access
access.init(app, sql, rows, db, digest, log)
import endpoints
endpoints.init(app, sql, rows, db, digest, data, log)
app.after_request(endpoints.audit)

import business
business.init(app, sql, log)

import events
events.init(app, sql, log)

import execution
execution.init(app, sql, log, digest)

import flows
flows.init(app, sql, log)

import mcp_gateway
mcp_gateway.init(app, sql, rows, db, log)

import home
home.init(app, sql, rows, get, put, log)

import services
services.init(app, sql, rows, get, put, log)

import ai_assist
ai_assist.init(app, sql, rows, get, put, log, data)
