from repository import rollback_on_error
import observe_config as cfg_env
"""Application credentials and read grants. Persist only token digests."""
import security,vault
import flask as f, secrets,time,hmac,json,re
def init(app, _sql, _rows, _db, _digest, _log):
 global sql, rows, db, digest, log
 sql, rows, db, digest, log = _sql, _rows, _db, _digest, _log
 with app.app_context():
  db().executescript("""
  create table if not exists api_budget(bucket text,t integer);
  create index if not exists api_budget_window on api_budget(bucket,t);
  create index if not exists api_budget_expiry on api_budget(t);
  create table if not exists permissions(c integer primary key,config text);
  create table if not exists tokens(k text primary key,c integer,parent text,kind text,route integer,version integer,expires integer);
  create table if not exists nonces(k text primary key,t integer);
  create table if not exists signing(c integer primary key,parent text,key text);
  create index if not exists token_owner on tokens(c,kind);
  create index if not exists token_expiry on tokens(expires);
  """)
  vault.migrate(db(),'signing')
 app.add_url_rule('/api/oauth/token','oauth',oauth,methods=['POST'])
 app.add_url_rule('/api/access','access',manage,methods=['POST'])
def settings(i):
 r=sql('select config from permissions where c=?',i).fetchone()
 return json.loads(r[0]) if r else dict(method='key',devices=[],links=[],rpm=60)
def mint(c,kind,ttl,route=0,version=0):
 now=int(time.time());key=secrets.token_urlsafe(32)
 sql('delete from tokens where expires<=?',now)
 # Enforce the per-client ceiling in the insert, including concurrent OAuth grants.
 if not sql('insert into tokens select ?,?,?,?,?,?,? where (select count(*) from tokens where c=? and kind=? and parent=?)<?',
            digest(key),c['id'],c['digest'],kind,route,version,now+ttl,c['id'],kind,c['digest'],cfg_env.limit('TOKEN_LIMIT',600,100000)).rowcount:
  f.abort(429)
 return key
@rollback_on_error(lambda:db())
def manage():
 x=f.request.json;op=x.get('op')
 db().execute('begin immediate')
 c=sql('select * from clients where id=?',x.get('id')).fetchone()
 if not c:f.abort(404)
 i=c['id'];out=dict(ok=True)
 if op=='device_read':
  cfg=settings(i)
  if cfg['method']!='device' or type(x.get('read')) is not bool:f.abort(400)
  cfg['device_read']=x['read']
  sql('update permissions set config=? where c=?',json.dumps(cfg),i)
  out['config']=cfg
  op+=' on' if cfg['device_read'] else ' off'
 elif op in ('save','clear'):
  if op=='save':
   cfg={k:x.get(k) for k in ['method','devices','links','rpm']}
   if cfg['method'] not in ['key','oauth','device','hmac'] or type(cfg['rpm'])!=int or not 1<=cfg['rpm']<=cfg_env.limit('MAX_RPM',600,60000):f.abort(400)
   if cfg['method']=='device':cfg['device_read']=x.get('device_read') is True
   for k in ('devices','links'):
    if not isinstance(cfg[k],list) or not all(isinstance(v,str) for v in cfg[k]):f.abort(400)
   sql('insert or replace into permissions values(?,?)',i,json.dumps(cfg))
  sql('delete from signing where c=?',i);sql('delete from tokens where c=?',i)
 else:
  if not c['digest']:f.abort(409)
  method=settings(i)['method']
  if op=='device' and method=='device':
   sql("delete from tokens where c=? and kind='device'",i)
   out=dict(secret=mint(c,'device',86400*90))
  elif op=='hmac' and method=='hmac':
   k=secrets.token_urlsafe(32)
   sql('insert or replace into signing values(?,?,?)',i,c['digest'],vault.seal(k,f'signing:{i}'))
   out=dict(secret=k)
  elif op=='link':
   r=sql('select * from routes where id=? and active=1 and p=?',x.get('route'),c['p']).fetchone()
   if not r or i not in json.loads(r['clients']):f.abort(403)
   key=mint(c,'link',600,r['id'],r['version'])
   out=dict(secret=(cfg_env.PUBLIC or cfg_env.PRIVATE or cfg_env.LOCAL)+'/share.html#'+str(c['p'])+'/'+r['slug']+'/'+key)
  else:f.abort(400)
 log('应用授权 '+op+' #'+str(i));db().commit()
 return out
def consume(bucket,rpm):
 now=int(time.time())
 db().execute('begin immediate')
 try:
  sql('delete from api_budget where t<=?',now-60)
  if sql('select count(*) from api_budget where bucket=?',bucket).fetchone()[0]>=rpm:
   f.abort(429)
  sql('insert into api_budget values(?,?)',bucket,now)
  db().commit()
 except Exception:
  db().rollback()
  raise

def client_budget(c):
 consume(f"{f.request.endpoint}:{c['id']}:{f.g.kind}",settings(c['id'])['rpm'])

def oauth():
 consume('oauth-source:'+security.source_ip(),cfg_env.limit('OAUTH_SOURCE_RPM',60,60000))
 a=f.request.authorization
 if f.request.form.get('grant_type')!='client_credentials':return dict(error='unsupported_grant_type'),400
 if f.request.form.get('scope','read')!='read':return dict(error='invalid_scope'),400
 if a and a.type=='basic' and a.username and a.password:
  c=sql('select * from clients where id=? and digest=?',a.username,digest(a.password)).fetchone()
  if c and settings(c['id'])['method']=='oauth':
   consume('oauth:'+str(c['id']),settings(c['id'])['rpm'])
   return dict(access_token=mint(c,'oauth',3600),token_type='Bearer',expires_in=3600,scope='read')
 return dict(error='invalid_client'),401,{'WWW-Authenticate':'Basic realm="Observe"'}
def identify(route=0,version=0):
 req=f.request;h=req.headers;auth=h.get('Authorization','')
 if auth.startswith('HMAC '):
  i,_,sig=auth[5:].partition(':')
  c=sql('select clients.*,signing.key as signing_key from clients join signing on clients.id=signing.c and clients.digest=signing.parent where clients.id=?',i).fetchone()
  ts=h.get('X-Time','');nonce=h.get('X-Nonce','')
  if not c or settings(c['id'])['method']!='hmac' or not re.fullmatch('[0-9]{10}',ts) or abs(time.time()-int(ts))>120 or not re.fullmatch('[a-zA-Z0-9_-]{16,80}',nonce):f.abort(401)
  msg=b'\n'.join([req.method.encode(),req.path.encode(),req.query_string,ts.encode(),nonce.encode(),req.get_data()])
  if not re.fullmatch('[0-9a-f]{64}',sig) or not hmac.compare_digest(hmac.digest(vault.reveal(c['signing_key'],'signing:'+str(c['id'])).encode(),msg,'sha256').hex(),sig):f.abort(401)
  sql('delete from nonces where t<?',time.time()-250)
  if not sql('insert or ignore into nonces values(?,?)',str(c['id'])+':'+nonce,int(time.time())).rowcount:f.abort(401)
  f.g.kind='hmac'
 else:
  kind='device' if h.get('X-Device-Token') else 'key'
  key=h.get('X-Device-Token') or (auth[7:] if auth.startswith('Bearer ') else h.get('X-API-Key',''))
  if not key:f.abort(401)
  k=digest(key)
  c=sql('select * from clients where digest=?',k).fetchone()
  if not c:
   t=sql('select * from tokens where k=? and expires>?',k,time.time()).fetchone()
   if not t:f.abort(401)
   if t['kind']=='link' and (not route or t['route']!=route or t['version']!=version):f.abort(403)
   if (kind=='device')!=(t['kind']=='device') or (kind!='device' and not auth.startswith('Bearer ')):f.abort(401)
   kind=t['kind']
   c=sql('select * from clients where id=? and digest=?',t['c'],t['parent']).fetchone()
  elif kind!='key':f.abort(401)
  if not c or (kind!='link' and settings(c['id'])['method']!=kind):f.abort(401)
  f.g.kind=kind
 f.g.client=c['id']
 return c
