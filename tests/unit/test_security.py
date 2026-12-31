import tempfile,os,sys,json,hashlib,struct
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

def make_virtual_authenticator():
 import cbor2
 from cryptography.hazmat.primitives.asymmetric import ec
 from cryptography.hazmat.primitives import hashes
 from webauthn.helpers import bytes_to_base64url
 priv=ec.generate_private_key(ec.SECP256R1())
 pub=priv.public_key().public_numbers()
 cred_id=os.urandom(32)
 cose_key=cbor2.dumps({
  1:2, 3:-7, -1:1,
  -2:pub.x.to_bytes(32,'big'),
  -3:pub.y.to_bytes(32,'big'),
 })
 state={'sign_count':0}

 def register(options, origin):
  rp_id=options['rp']['id']
  client_data=json.dumps({
   'type':'webauthn.create',
   'challenge':options['challenge'],
   'origin':origin,
   'crossOrigin':False,
  }).encode()
  rp_hash=hashlib.sha256(rp_id.encode()).digest()
  flags=bytes([0x01|0x04|0x40]) # UP | UV | AT
  sign_count=struct.pack('>I',state['sign_count'])
  aaguid=b'\x00'*16
  attested=aaguid+struct.pack('>H',len(cred_id))+cred_id+cose_key
  auth_data=rp_hash+flags+sign_count+attested
  att_obj=cbor2.dumps({'fmt':'none','attStmt':{},'authData':auth_data})
  cid=bytes_to_base64url(cred_id)
  return {
   'id':cid,
   'rawId':cid,
   'type':'public-key',
   'response':{
    'clientDataJSON':bytes_to_base64url(client_data),
    'attestationObject':bytes_to_base64url(att_obj),
    'transports':['internal'],
   },
  }

 def authenticate(options, origin, force_sign_count=None):
  rp_id=options['rpId']
  if force_sign_count is None:
   state['sign_count']+=1
   sc=state['sign_count']
  else:
   sc=force_sign_count
  client_data=json.dumps({
   'type':'webauthn.get',
   'challenge':options['challenge'],
   'origin':origin,
   'crossOrigin':False,
  }).encode()
  rp_hash=hashlib.sha256(rp_id.encode()).digest()
  flags=bytes([0x01|0x04]) # UP | UV
  auth_data=rp_hash+flags+struct.pack('>I',sc)
  sig=priv.sign(auth_data+hashlib.sha256(client_data).digest(),ec.ECDSA(hashes.SHA256()))
  cid=bytes_to_base64url(cred_id)
  return {
   'id':cid,
   'rawId':cid,
   'type':'public-key',
   'response':{
    'clientDataJSON':bytes_to_base64url(client_data),
    'authenticatorData':bytes_to_base64url(auth_data),
    'signature':bytes_to_base64url(sig),
    'userHandle':None,
   },
  }
 return register,authenticate

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,security,pyotp
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private'
  private={'Origin':'http://127.0.0.1:13020'}
  public={'Origin':'https://public.example.org','X-Observe-Gateway':'external'}
  mail=[]
  security.deliver=mail.append
  def post(h,path='login',expect=200,**args):
   r=c.post('/api/'+path,json=args,headers=h)
   assert r.status_code==expect,(path,r.status_code,expect,r.get_data(as_text=True))
   return r.json
  def login(h,**kw):
   d=dict(password='sample',**kw)
   r=post(h,**d)
   if 'challenge' in r:r=post(h,**d,challenge=r['challenge'],code=mail[-1])
   h['X-Session']=r['token'];return r
  def verify(h,code=None):
   d=dict(password='sample',op='verify')
   r=post(h,'security',**d)
   if 'challenge' in r:post(h,'security',**d,challenge=r['challenge'],code=mail[-1])
   elif r.get('totp'):post(h,'security',**d,method='totp',code=code)

  from concurrent.futures import ThreadPoolExecutor
  from threading import Barrier
  import passkey
  with server.app.test_request_context(headers={'X-Observe-Gateway':'unknown'}):
   assert security.zone()=='public'
  with server.app.test_request_context(base_url='http://127.0.0.1:13020',environ_base={'REMOTE_ADDR':'127.0.0.1'}):
   assert security.zone()=='private'
  with server.app.app_context():
   challenge=passkey._save_challenge('login','public','public.example.org',b'challenge')
  barrier=Barrier(4)
  def consume_once(_):
   with server.app.app_context():
    barrier.wait(timeout=10)
    return passkey._consume_challenge('login','public','public.example.org',challenge)
  with ThreadPoolExecutor(4) as pool:
   assert list(pool.map(consume_once,range(4))).count(b'challenge')==1
  # 1. Existing regression checks
  browser={**private,'X-Observe-Browser':'1'}
  response=c.post('/api/login',json={'password':'sample'},headers=browser)
  assert response.json=={'ok':True}
  cookie=response.headers['Set-Cookie']
  assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie
  assert c.get('/api/auth/methods',headers=browser).json['active']
  assert c.get('/api/dashboard',headers=private).status_code==401
  post({**browser,'Origin':'https://other.example.org'},'action',403,op='logout')
  post(browser,'action',op='logout')
  assert not c.get('/api/auth/methods',headers=browser).json['active']
  login(private);login(public)
  assert c.get('/api/monitor/settings',headers={**public,'X-Session':private['X-Session']}).status_code==401
  post(public,'security',428,op='profile',profile='personal',previous='inherit')
  post(public,'action',428,op='project',name='test')
  verify(public)
  from unittest.mock import patch
  config=security.cfg_env
  post(public,'security',403,op='profile',profile='personal',previous='inherit')
  if sys.platform=='linux':
   with patch.dict(os.environ,OBSERVE_WEB_PROFILE='1',OBSERVE_SECURITY_PROFILE='strict'),patch.object(config,'PROFILE_MARKER',Path(tmp)/'current'):
    post(public,'security',400,op='profile',profile='invalid',previous='inherit')
    post(public,'security',op='profile',profile='personal',previous='inherit')
    assert config.personal('DOCKER_AUTO') and config.personal('SSH_LAN') and config.personal('AI_LOCAL')
    post(public,'security',409,op='profile',profile='strict',previous='inherit')
    config.PROFILE_MARKER.unlink()
    assert not config.personal('DOCKER_AUTO')
    with server.app.app_context():
     security.publish_profile(server.get('security_profile'))
    assert config.personal('DOCKER_AUTO')
    post(public,'security',op='profile',profile='strict',previous='personal')
    assert not config.personal('SSH_LAN')
    os.environ['OBSERVE_SECURITY_PROFILE']='personal'
    assert not config.personal('AI_LOCAL')
    post(public,'security',op='profile',profile='inherit',previous='strict')
    assert config.personal('AI_LOCAL')
  post(public,'action',op='project',name='test')
  post(public,'action',op='client',id=1,status=True,name='a')
  key=post(public,'action',op='issue',id=1)['secret']
  server.data=lambda:{'data':{}}
  def check(n):assert c.get('/api/v1/status?project=2',headers={'Authorization':'Bearer '+key}).status_code==n
  check(403);post(public,'security',op='share',id=1,project=2);check(200);post(public,'security',op='unshare',id=1,project=2);check(403)
  post(public,'security',op='policy',zone='public',policy=dict(method='email',days=1,hours=1,step=True))
  r=login(public,remember=True);before=len(mail);login(public,trusted=r['trusted']);assert len(mail)==before
  verify(public);post(public,'security',op='forget',id=server.digest(r['trusted']))
  assert c.get('/api/dashboard',headers=public).status_code==401
  verify(private);s=post(private,'action',op='enroll')['seed']
  codes=post(private,'action',op='confirm',code=pyotp.TOTP(s).now())['secret'].splitlines()
  login(private,code=codes[1]);post(private,expect=400,password='sample',code=codes[1])
  print('PASS challenge, trust revoke, step-up, sharing, recovery, isolation')

  # 2. Passkey registration & multi-method free choice
  with server.app.app_context():
   server.sql("delete from logs where event='发送验证码'")
  login(public);verify(public)
  # Cannot enable passkey in policy before registering any passkey
  post(public,'security',400,op='policy',zone='public',policy=dict(methods=['passkey'],days=0,hours=4,step=True))
  # Legacy policy auto-migration compatibility ('auto' / 'email' / 'totp')
  with server.app.app_context():
   server.put('policyprivate',json.dumps(dict(method='auto',hours=6,days=2,step=False)))
   assert security.policy('private')['methods']==['totp']
   server.put('policyprivate',json.dumps(dict(method='email',hours=6,days=2,step=False)))
   assert security.policy('private')['methods']==['email']
   server.put('policyprivate',json.dumps(dict(method='auto',hours=8,days=0,step=False)))
  # Pure IP origin cannot register passkey
  verify(private,code=codes[3])
  post(private,'security',400,op='passkey_register_begin')
  # Private zone allows empty methods (password-only)
  post(private,'security',op='policy',zone='private',policy=dict(methods=[],days=0,hours=4,step=False))
  r_priv_pw=post(private,password='sample')
  assert 'token' in r_priv_pw
  private['X-Session']=r_priv_pw['token']
  # Public HTTPS domain registers passkey
  reg_fn,auth_fn=make_virtual_authenticator()
  beg=post(public,'security',op='passkey_register_begin')
  cred=reg_fn(beg['webauthn'],'https://public.example.org')
  reg_res=post(public,'security',op='passkey_register_complete',challenge=beg['challenge'],credential=cred,name='Test Key')
  pk_id=reg_res['passkey']['id']
  post(public,'security',400,op='policy',zone='private',policy=dict(methods=['passkey'],days=0,hours=4,step=True))
  # Deleting unknown passkey returns 404
  post(public,'security',404,op='passkey_delete',id='nonexistent-key')

  # Public policy rejects empty methods
  post(public,'security',400,op='policy',zone='public',policy=dict(methods=[],days=0,hours=4,step=True))
  # Disallowed method rejected when policy only enables ['email','totp']
  post(public,'security',op='policy',zone='public',policy=dict(methods=['email','totp'],days=0,hours=4,step=True))
  post(public,expect=400,password='sample',method='passkey')
  # Enable all 3 methods on public (with trusted device days=2)
  r_tmp=post(public,password='sample',method='totp',code=codes[4])
  public['X-Session']=r_tmp['token']
  # Step-up via password + multi-method free choice (choose=True -> pick totp)
  st_ch=post(public,'security',op='verify',password='sample')
  assert st_ch.get('choose') is True and set(st_ch['methods'])=={'email','totp'}
  post(public,'security',op='verify',password='sample',method='totp',code=codes[5])
  post(public,'security',op='policy',zone='public',policy=dict(methods=['passkey','totp','email'],days=2,hours=4,step=True))

  # GET /api/auth/methods reports passkey_login correctly
  m_pub=c.get('/api/auth/methods',headers={'Host':'public.example.org','X-Observe-Gateway':'external'}).json
  assert m_pub['passkey_login'] is True
  m_priv=c.get('/api/auth/methods',headers={'Host':'127.0.0.1:13020'}).json
  assert m_priv['passkey_login'] is False

  # Password login returns choose=True without eagerly sending email
  before_mail=len(mail)
  ch=post(public,password='sample')
  assert ch.get('choose') is True and set(ch['methods'])=={'passkey','totp','email'}
  assert len(mail)==before_mail

  # Choice A: TOTP recovery code
  r_totp=post(public,password='sample',method='totp',code=codes[2])
  assert 'token' in r_totp

  # Choice B: Email on-demand
  r_em_beg=post(public,password='sample',method='email')
  assert 'challenge' in r_em_beg and len(mail)==before_mail+1
  r_em=post(public,password='sample',method='email',challenge=r_em_beg['challenge'],code=mail[-1])
  assert 'token' in r_em

  # Choice C: Passkey as 2FA after password
  r_pk_beg=post(public,password='sample',method='passkey')
  assert 'webauthn' in r_pk_beg
  a_cred=auth_fn(r_pk_beg['webauthn'],'https://public.example.org')
  r_pk=post(public,password='sample',method='passkey',challenge=r_pk_beg['challenge'],credential=a_cred)
  assert 'token' in r_pk

  # Passwordless Passkey one-click login with remember=True issues trusted device
  pl_beg=post(public,'passkey/login/begin')
  pl_cred=auth_fn(pl_beg['webauthn'],'https://public.example.org')
  pl_res=post(public,'passkey/login/complete',challenge=pl_beg['challenge'],credential=pl_cred,remember=True)
  assert 'token' in pl_res and 'trusted' in pl_res
  public['X-Session']=pl_res['token']
  # Trusted device from passkey login bypasses 2FA on subsequent password login
  r_tr=post(public,password='sample',trusted=pl_res['trusted'])
  assert 'token' in r_tr

  web={**public,'X-Observe-Browser':'1'}
  begin=post(web,'passkey/login/begin')
  cred=auth_fn(begin['webauthn'],'https://public.example.org')
  response=c.post('/api/passkey/login/complete',headers=web,json=dict(challenge=begin['challenge'],credential=cred,remember=True))
  cookies=response.headers.getlist('Set-Cookie')
  assert response.json=={'ok':True} and len(cookies)==2
  assert all(cookie.startswith('__Host-observe_') and 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=Strict' in cookie for cookie in cookies)
  assert post(web,password='sample')=={'ok':True}
  trusted_cookie=c.get_cookie('__Host-observe_trusted')
  assert trusted_cookie.value.startswith('sealed:v1:')
  with server.app.test_request_context(headers=web):
   trusted_id=server.sql('select trustid from sessions where id=?',server.digest(c.get_cookie('__Host-observe_sid').value)).fetchone()[0]
  post(web,'action',400,op='logout',forget_device='false')
  post(web,'action',op='logout')
  assert c.get_cookie('__Host-observe_trusted') and not c.get_cookie('__Host-observe_sid')
  assert post(web,password='sample')=={'ok':True}
  post(web,'action',op='logout',forget_device=True)
  assert not c.get_cookie('__Host-observe_trusted') and not c.get_cookie('__Host-observe_sid')
  with server.app.app_context():
   assert not server.sql('select 1 from trusted where id=?',trusted_id).fetchone()
   assert not server.sql('select 1 from sessions where trustid=?',trusted_id).fetchone()
   assert server.sql('select 1 from trusted where id=?',server.digest(pl_res['trusted'])).fetchone()
  c.set_cookie('__Host-observe_trusted',trusted_cookie.value,secure=True)
  assert 'ok' not in post(web,password='sample')
  c.set_cookie('__Host-observe_trusted',trusted_cookie.value[:-6]+'AAAAAA',secure=True)
  assert 'ok' not in post(web,password='sample')
  # Wrong origin inside clientDataJSON must fail
  bad_beg=post(public,'passkey/login/begin')
  bad_cred=auth_fn(bad_beg['webauthn'],'https://evil.example.org')
  post(public,'passkey/login/complete',400,challenge=bad_beg['challenge'],credential=bad_cred)

  # Replay of same challenge must fail
  post(public,'passkey/login/complete',400,challenge=pl_beg['challenge'],credential=pl_cred)

  # SignCount rollback must fail
  rb_beg=post(public,'passkey/login/begin')
  rb_cred=auth_fn(rb_beg['webauthn'],'https://public.example.org',force_sign_count=1)
  post(public,'passkey/login/complete',400,challenge=rb_beg['challenge'],credential=rb_cred)

  # Direct Passkey step-up unlocks sensitive operation without password
  post(public,'action',428,op='project',name='pk-proj')
  st_beg=post(public,'security',op='passkey_step_begin')
  st_cred=auth_fn(st_beg['webauthn'],'https://public.example.org')
  post(public,'security',op='passkey_step_complete',challenge=st_beg['challenge'],credential=st_cred)
  post(public,'action',op='project',name='pk-proj')

  # Anti-lockout: cannot delete last passkey when public policy only has ['passkey']
  post(public,'security',op='policy',zone='public',policy=dict(methods=['passkey'],days=0,hours=4,step=True))
  pl_beg2=post(public,'passkey/login/begin')
  pl_cred2=auth_fn(pl_beg2['webauthn'],'https://public.example.org')
  public['X-Session']=post(public,'passkey/login/complete',challenge=pl_beg2['challenge'],credential=pl_cred2)['token']
  st_beg2=post(public,'security',op='passkey_step_begin')
  post(public,'security',op='passkey_step_complete',challenge=st_beg2['challenge'],credential=auth_fn(st_beg2['webauthn'],'https://public.example.org'))
  post(public,'security',409,op='passkey_delete',id=pk_id)

  # Switch policy back to ['email','passkey'] then deletion succeeds
  post(public,'security',op='policy',zone='public',policy=dict(methods=['email','passkey'],days=0,hours=4,step=True))
  pl_beg3=post(public,'passkey/login/begin')
  public['X-Session']=post(public,'passkey/login/complete',challenge=pl_beg3['challenge'],credential=auth_fn(pl_beg3['webauthn'],'https://public.example.org'))['token']
  st_beg3=post(public,'security',op='passkey_step_begin')
  post(public,'security',op='passkey_step_complete',challenge=st_beg3['challenge'],credential=auth_fn(st_beg3['webauthn'],'https://public.example.org'))
  post(public,'security',op='passkey_delete',id=pk_id)

  # Verify nginx template rate-limits passkey login
  nginx_tpl=(Path(__file__).resolve().parents[2]/'deploy'/'nginx'/'observe.conf.template').read_text(encoding='utf-8')
  assert 'location ^~ /api/passkey/login/' in nginx_tpl and 'limit_req zone=observe_login' in nginx_tpl
  print('PASS passkey register, multi-method choice, passwordless login, replay/rollback, step-up, anti-lockout')

  # 3. Retry countdown
  for _ in range(10):
   c.post('/api/login',headers=private,json=dict(password='wrong'))
  r=c.post('/api/login',headers=private,json=dict(password='sample'))
  assert r.status_code==429 and 0<int(r.headers['Retry-After'])<=181
  assert c.post('/api/login',headers={**private,'X-Forwarded-For':'192.0.2.2'},json=dict(password='sample')).status_code==200
  assert c.post('/api/login',headers=public,json=dict(password='wrong')).status_code==400
  print('PASS retry countdown')
