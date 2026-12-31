from repository import rollback_on_error
import observe_config as cfg_env
import threading
import passkey
import vault
from nacl.exceptions import CryptoError
import ipaddress
import flask as f, time, json, secrets, hmac, os, ssl, smtplib
from pathlib import Path
from email.message import EmailMessage

ALL_METHODS = ('passkey', 'totp', 'email')

def credentials(key):
 return (Path(os.environ['CREDENTIALS_DIRECTORY']) / key).read_text().strip()

def deliver(code):
 m = json.loads(credentials('mail'))
 msg = EmailMessage()
 msg['Subject'] = 'Observe 登录验证'
 msg['From'] = m['sender']; msg['To'] = m['recipients'][0]
 msg.set_content('验证码 ' + code + '，5 分钟内有效。请勿转发。')
 send_mail(m, msg)

def send_mail(m, msg):
 ctx = ssl.create_default_context()
 if m['security'] == 'ssl':
  client = smtplib.SMTP_SSL(m['host'], m['port'], timeout=10, context=ctx)
 elif m['security'] == 'starttls':
  client = smtplib.SMTP(m['host'], m['port'], timeout=10); client.starttls(context=ctx)
 else:
  raise ValueError()
 with client:
  if m['username']:
   client.login(m['username'], m['password'])
  client.send_message(msg)

profile_lock = threading.Lock()


def publish_profile(choice):
 # The platform is the sole writer. Atomic replacement is visible to the
 # collector and socket-activated helper without restarting either service.
 marker = cfg_env.PROFILE_MARKER
 mode = cfg_env.env.get('OBSERVE_SECURITY_PROFILE','strict') if choice=='inherit' else choice
 pending = marker.with_name('pending')
 pending.unlink(missing_ok=True)
 pending.symlink_to('personal' if mode=='personal' else 'strict')
 pending.replace(marker)


def change_profile(x):
 if not cfg_env.web_profile_enabled():f.abort(403)
 choice=x.get('profile')
 if choice not in ('personal','strict','inherit'):f.abort(400)
 with profile_lock:
  with db():
   sql('begin immediate')
   previous=get('security_profile') or 'inherit'
   if x.get('previous')!=previous:f.abort(409)
   put('security_profile',choice)
   log('安全模式 · '+previous+' → '+choice+' · '+zone())
   try:
    publish_profile(choice)
    db().commit()
   except Exception:
    publish_profile(previous)
    raise
 return dict(ok=True)


def install(app, _db, _sql, _log, _get, _put, _password, _otp, _rows, _digest):
 global db, sql, log, get, put, password, otp, rows, digest
 db, sql, log, get, put, password, otp, rows, digest = _db, _sql, _log, _get, _put, _password, _otp, _rows, _digest
 passkey.init(app, db, sql, rows, digest)
 with app.app_context():
  db().executescript("""
  create index if not exists auth_event_time on logs(event,t);
  create table if not exists grants(client integer,project integer,primary key(client,project));
  create table if not exists trusted(id text primary key,zone text,ua text,expires int);
  create table if not exists codes(id text primary key,code text,expires int);
  """)
  if cfg_env.web_profile_enabled():
   publish_profile(get('security_profile') or 'inherit')
  for col, typ in [('zone', "text default 'private'"), ('ua', "text default ''"), ('trustid', 'text')]:
   if col not in [x[1] for x in sql('pragma table_info(sessions)')]:
    sql('alter table sessions add column ' + col + ' ' + typ)
 app.add_url_rule('/api/login', 'login_v2', login, methods=['POST'])
 app.add_url_rule('/api/auth/methods', 'auth_methods', auth_methods, methods=['GET'])
 app.add_url_rule('/api/passkey/login/begin', 'passkey_login_begin', passkey_login_begin, methods=['POST'])
 app.add_url_rule('/api/passkey/login/complete', 'passkey_login_complete', passkey_login_complete, methods=['POST'])
 app.add_url_rule('/api/security', 'security', manage, methods=['POST'])

def _normalize_methods(raw, z):
 if isinstance(raw.get('methods'), list):
  seen = []
  for m in raw['methods']:
   if m in ALL_METHODS and m not in seen:
    seen.append(m)
  return seen
 m = raw.get('method')
 if m == 'auto':
  return ['totp'] if get('totp') else []
 if m in ALL_METHODS:
  return [m]
 return ['email'] if z == 'public' else (['totp'] if get('totp') else [])

def policy(z):
 raw = json.loads(get('policy' + z) or '{}')
 if not raw:
  return dict(methods=['email'] if z == 'public' else (['totp'] if get('totp') else []), hours=8, days=0, step=z == 'public')
 return dict(
  methods=_normalize_methods(raw, z),
  hours=int(raw.get('hours', 8)),
  days=int(raw.get('days', 0)),
  step=bool(raw.get('step', z == 'public')),
 )

def available_methods(z, rp_id=None):
 if rp_id is None:
  rp_id = passkey.request_rp_id()
 out = []
 for m in policy(z)['methods']:
  if m == 'totp' and not get('totp'):
   continue
  if m == 'passkey' and (not rp_id or not passkey.has_passkeys(rp_id)):
   continue
  out.append(m)
 return out

def local_peer():
 return f.request.remote_addr in ('127.0.0.1', '::1')

def zone():
 r = f.request
 gateway = r.headers.get('X-Observe-Gateway')
 if local_peer() and (gateway == 'private' or
     (gateway is None and 'http://' + r.host == cfg_env.LOCAL and 'X-Forwarded-For' not in r.headers)):
  return 'private'
 return 'public'

def source_ip():
 r = f.request
 ip = r.remote_addr
 if local_peer() and r.headers.get('X-Observe-Gateway') in ('external', 'private'):
  ip = r.headers.get('X-Forwarded-For', ip)
 try:
  return str(ipaddress.ip_address(ip))
 except ValueError:
  f.abort(400)

def rp_for(z):
 origin = cfg_env.PUBLIC if z == 'public' else cfg_env.PRIVATE
 host = cfg_env.urlsplit(origin).hostname
 return '' if passkey.is_ip_host(host) else host.lower()

def failed_login():
 return '登录失败 · ' + zone() + ' · ' + digest(source_ip())[:16]

def throttle(event, seconds, limit):
 now = time.time()
 row = sql('select t from logs where event=? and t>? order by t desc limit 1 offset ?', event, now - seconds, limit - 1).fetchone()
 if row:
  wait = max(1, int(row[0] + seconds - now) + 1)
  f.abort(f.make_response((dict(wait=wait), 429, {'Retry-After': str(wait)})))

def require_code(x, step=False):
 z = zone(); now = int(time.time()); rp_id = passkey.request_rp_id()
 avail = available_methods(z, rp_id)
 if not avail:
  if z == 'private' and not policy(z)['methods']:
   return
  f.abort(403)
 method = str(x.get('method') or '')
 if not method:
  if len(avail) == 1:
   method = avail[0]
   if method == 'passkey' and not x.get('credential'):
    f.abort(f.jsonify(choose=True, methods=avail))
  else:
   if x.get('credential') and 'passkey' in avail:
    method = 'passkey'
   elif x.get('challenge') and x.get('code') and 'email' in avail:
    method = 'email'
   elif x.get('code') and 'totp' in avail:
    method = 'totp'
   else:
    f.abort(f.jsonify(choose=True, methods=avail))
 if method not in avail:
  f.abort(400)
 if method == 'totp':
  if not x.get('code'):
   f.abort(f.jsonify(totp=True, method='totp', methods=avail))
  if get('totp') and otp(str(x.get('code', ''))):
   return
  log(failed_login()); f.abort(400)
 if method == 'email':
  cid = digest(z + ('step' + f.g.sid if step else 'login') + str(x.get('challenge', '')))
  if x.get('code') and sql('delete from codes where id=? and code=? and expires>?', cid, digest(str(x.get('code', ''))), now).rowcount:
   return
  if not x.get('code'):
   throttle('发送验证码', 300, 4)
   code = str(secrets.randbelow(90000000) + 10000000)
   key = secrets.token_urlsafe(24)
   cid = digest(z + ('step' + f.g.sid if step else 'login') + key)
   log('发送验证码')
   try:
    deliver(code)
   except Exception:
    f.abort(503)
   sql('delete from codes where expires<=?', now)
   sql('insert into codes values(?,?,?)', cid, digest(code), now + 300)
   f.abort(f.jsonify(challenge=key, method='email', methods=avail))
  log(failed_login()); f.abort(400)
 if method == 'passkey':
  sid = f.g.sid if step else ''
  kind = 'step' if step else '2fa'
  if not x.get('credential'):
   res = passkey.begin_auth(kind, z, sid)
   res.update(method='passkey', methods=avail)
   f.abort(f.jsonify(res))
  if passkey.complete_auth(kind, z, x.get('challenge'), x.get('credential'), sid):
   return
  log(failed_login()); f.abort(400)
 log(failed_login()); f.abort(400)

def verify(x):
 throttle(failed_login(), 180, 10)
 if not hmac.compare_digest(password().encode(), str(x.get('password', '')).encode()):
  log(failed_login()); f.abort(400)

def browser():
 return f.request.headers.get('X-Observe-Browser') == '1'

def cookie_name(kind):
 return ('__Host-observe_' if zone() == 'public' else 'observe_private_') + kind

def session_key():
 if browser(): return f.request.cookies.get(cookie_name('sid'), '')
 return f.request.headers.get('X-Session', '')

def trusted_id(x, z):
 if not browser():
  return digest(str(x.get('trusted', '')))
 value = f.request.cookies.get(cookie_name('trusted'), '')
 if not value.startswith(vault.PREFIX): return ''
 try:
  return vault.reveal(value, 'browser-trust:' + z)
 except (CryptoError, ValueError):
  return ''

def _issue_session(z, remember=False, existing_tid=None, suffix=''):
 p = policy(z); now = int(time.time())
 ua = f.request.user_agent.string[:180]
 key = secrets.token_urlsafe(32); out = dict(token=key)
 tid = existing_tid
 if not tid and remember and p['days']:
  out['trusted'] = secrets.token_urlsafe(36); tid = digest(out['trusted'])
  sql('insert into trusted values(?,?,?,?)', tid, z, ua, now + 86400 * p['days'])
 sql('delete from sessions where until<=?', now)
 sql('delete from trusted where expires<=?',now)
 sql("delete from prefs where k glob 'recent*' and not exists(select 1 from sessions where id=substr(prefs.k,7))")
 sql('insert into sessions values(?,?,?,?,?)', digest(key), now + 3600 * p['hours'], z, ua, tid)
 log('管理员登录 · ' + z + suffix)
 if not browser(): return out
 response = f.jsonify(ok=True)
 options = dict(httponly=True, secure=z == 'public' or f.request.headers.get('Origin','').startswith('https://'), samesite='Strict', path='/')
 response.set_cookie(cookie_name('sid'), key, **options)
 if 'trusted' in out:
  # The browser stores only the sealed record ID, never the API credential.
  record = vault.seal(tid, 'browser-trust:' + z)
  response.set_cookie(cookie_name('trusted'), record, max_age=86400*p['days'], **options)
 return response

def logout(forget):
 if type(forget) is not bool:f.abort(400)
 z=zone()
 with db():
  db().execute('begin immediate')
  if forget:
   if not browser():f.abort(400)
   tid=trusted_id({},z)
   if tid:
    sql('delete from trusted where id=? and zone=?',tid,z)
    sql('delete from sessions where trustid=? and zone=?',tid,z)
  sql('delete from sessions where id=?',f.g.sid)
 if browser():
  @f.after_this_request
  def clear_session(response):
   secure=z=='public' or f.request.headers.get('Origin','').startswith('https://')
   for kind in (('sid','trusted') if forget else ('sid',)):
    response.delete_cookie(cookie_name(kind),secure=secure,httponly=True,samesite='Strict')
   return response

def login():
 x = f.request.json; verify(x); z = zone(); p = policy(z); now = int(time.time())
 ua = f.request.user_agent.string[:180]; tid = trusted_id(x, z)
 valid = bool(p['days'] and sql('select 1 from trusted where id=? and zone=? and expires>? and ua=?', tid, z, now, ua).fetchone())
 if not valid:
  require_code(x)
 return _issue_session(z, remember=bool(x.get('remember')), existing_tid=tid if valid else None)

def auth_methods():
 z = zone(); rp_id = passkey.request_rp_id()
 can_pk = bool(rp_id and 'passkey' in policy(z)['methods'] and passkey.has_passkeys(rp_id))
 active = browser() and bool(sql('select 1 from sessions where id=? and until>? and zone=?', digest(session_key()), time.time(), z).fetchone())
 return dict(zone=z, passkey_login=can_pk, active=active)

def passkey_login_begin():
 throttle(failed_login(), 180, 10)
 z = zone(); _, rp_id = passkey.require_origin_rp()
 if 'passkey' not in policy(z)['methods'] or not passkey.has_passkeys(rp_id):
  f.abort(400)
 return passkey.begin_auth('login', z)

def passkey_login_complete():
 throttle(failed_login(), 180, 10)
 x = f.request.json; z = zone()
 if 'passkey' not in policy(z)['methods']:
  f.abort(400)
 if not passkey.complete_auth('login', z, x.get('challenge'), x.get('credential')):
  log(failed_login()); f.abort(400)
 return _issue_session(z, remember=bool(x.get('remember')), suffix=' · passkey')

def gate():
 if zone() == 'public' and (not cfg_env.PUBLIC or f.request.headers.get('Origin') != cfg_env.PUBLIC) and f.request.method == 'POST':
  f.abort(403)
 if zone() == 'private' and f.request.headers.get('Origin') == cfg_env.PUBLIC:
  f.abort(403)

def sensitive():
 r = f.request
 if r.method != 'POST':
  return
 op = r.json.get('op')
 if r.path == '/api/business' and op == 'list': return
 if r.path == '/api/security' and op in ('verify', 'passkey_step_begin', 'passkey_step_complete'): return
 if r.path == '/api/action' and op in ('logout', 'layout'): return
 if r.path == '/api/home' and op in ('save_views', 'save_shortcuts'): return
 if r.path == '/api/prefs' and op in ('save', 'reset', 'export', 'import'): return
 if r.path == '/api/ai/generate': return
 if policy(zone())['step'] or r.path == '/api/security' or op == 'enroll':
  if int(get('recent' + f.g.sid) or 0) < time.time() - 300:
   f.abort(428)

@rollback_on_error(lambda:db())
def manage():
 x = f.request.json; op = x.get('op')
 if op in ('end','forget') and not isinstance(x.get('id'),str):f.abort(400)
 if op in ('share','unshare') and not all(str(x.get(k)).isascii() and str(x.get(k)).isdigit()
     and len(str(x[k]))<=19 and 0<int(x[k])<2**63 for k in ('id','project')):f.abort(400)
 if op == 'profile':return change_profile(x)
 if op == 'verify':
  verify(x); require_code(x, True); put('recent' + f.g.sid, str(int(time.time()))); return dict(ok=True)
 if op == 'passkey_step_begin':
  z = zone()
  if 'passkey' not in policy(z)['methods']:
   f.abort(400)
  return passkey.begin_auth('step', z, f.g.sid)
 if op == 'passkey_step_complete':
  throttle(failed_login(), 180, 10)
  z = zone()
  if 'passkey' not in policy(z)['methods']:
   f.abort(400)
  if not passkey.complete_auth('step', z, x.get('challenge'), x.get('credential'), f.g.sid):
   log(failed_login()); f.abort(400)
  put('recent' + f.g.sid, str(int(time.time()))); return dict(ok=True)
 if op == 'passkey_register_begin':
  return passkey.begin_register(zone(), f.g.sid)
 if op == 'passkey_register_complete':
  item = passkey.complete_register(zone(), f.g.sid, x.get('challenge'), x.get('credential'), x.get('name'))
  log('注册通行密钥 · ' + item['name'])
  return dict(ok=True, passkey=item)
 if op == 'passkey_delete':
  db().execute('begin immediate')
  cid = str(x.get('id') or '')
  row = sql('select rp_id from passkeys where id=?', cid).fetchone()
  if not row:
   f.abort(404)
  remaining = sql('select count(*) from passkeys where id<>? and rp_id=?', cid, row['rp_id']).fetchone()[0]
  if remaining == 0 and any(row['rp_id'] == rp_for(z) and policy(z)['methods'] == ['passkey']
                            for z in ('public', 'private')):
   f.abort(409)
  passkey.delete_passkey(cid)
  log('删除通行密钥')
  db().commit()
  return dict(ok=True)
 if op == 'policy':
  z = x.get('zone'); p = x.get('policy')
  if z not in ('public', 'private') or not isinstance(p, dict):
   f.abort(400)
  if 'methods' in p:
   if not isinstance(p['methods'], list):
    f.abort(400)
   methods = []
   for m in p['methods']:
    if m not in ALL_METHODS:
     f.abort(400)
    if m not in methods:
     methods.append(m)
  elif 'method' in p:
   m = p['method']
   if m not in (['email', 'totp', 'passkey'] if z == 'public' else ['auto', 'email', 'totp', 'passkey']):
    f.abort(400)
   methods = ([] if not get('totp') else ['totp']) if m == 'auto' else [m]
  else:
   f.abort(400)
  if z == 'public' and not methods:
   f.abort(400)
  if 'totp' in methods and not get('totp'):
   f.abort(400)
  db().execute('begin immediate')
  if 'passkey' in methods and (not rp_for(z) or not passkey.has_passkeys(rp_for(z))):
   f.abort(400)
  if not all(str(p.get(k)).isascii() and str(p.get(k)).isdigit() and len(str(p[k])) <= 3
             for k in ('hours','days')) or not isinstance(p.get('step'),bool):
   f.abort(400)
  if not 1 <= int(p['hours']) <= 720 or not 0 <= int(p['days']) <= 30:
   f.abort(400)
  put('policy' + z, json.dumps(dict(hours=int(p['hours']), days=int(p['days']), methods=methods, step=bool(p['step']))))
  sql('delete from trusted where zone=?', z); sql('delete from sessions where zone=?', z)
  db().commit()
 elif op == 'end':
  sql('delete from sessions where id=?', x['id'])
 elif op == 'forget':
  sql('delete from trusted where id=?', x['id']); sql('delete from sessions where trustid=?', x['id'])
 elif op in ['share', 'unshare']:
  i = x['id']; p = x['project']
  if not sql('select 1 from clients c,projects p where c.id=? and p.id=? and p.id<>c.p and c.scope=?', i, p, 'status').fetchone():
   f.abort(400)
  if op == 'share':
   sql('insert or ignore into grants values(?,?)', i, p)
  else:
   sql('delete from grants where client=? and project=?', i, p)
 else:
  f.abort(400)
 log('安全设置 · ' + op); return dict(ok=True)

def info():
 z = zone(); rp_id = passkey.request_rp_id()
 return dict(
  zone=z,
  profile=cfg_env.security_profile(),
  profile_choice=get('security_profile') or 'inherit',
  profile_default=cfg_env.env.get('OBSERVE_SECURITY_PROFILE','strict'),
  profile_enabled=cfg_env.web_profile_enabled(),
  rp_id=rp_id,
  policies={k: policy(k) for k in ['public', 'private']},
  current=f.g.sid,
  device_trusted=browser() and bool(sql('select 1 from trusted where id=? and zone=? and expires>?',trusted_id({},z),z,time.time()).fetchone()),
  sessions=rows('select id,ua,zone,until from sessions where until>?', time.time()),
  trusted=rows('select * from trusted where expires>?', time.time()),
  grants=rows('select * from grants'),
  passkeys=passkey.list_passkeys(),
  step_passkey='passkey' in available_methods(z, rp_id),
 )
