import ipaddress, json, secrets, time
from urllib.parse import urlsplit
import flask as f
import webauthn
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
 AuthenticatorSelectionCriteria,
 AuthenticatorTransport,
 PublicKeyCredentialDescriptor,
 ResidentKeyRequirement,
 UserVerificationRequirement,
)

USER_ID = b'observe-admin'
RP_NAME = 'Observe'
VALID_TRANSPORTS = {t.value: t for t in AuthenticatorTransport}

def init(app, _db, _sql, _rows, _digest):
 global db, sql, rows, digest
 db, sql, rows, digest = _db, _sql, _rows, _digest
 with app.app_context():
  db().executescript("""
  create table if not exists passkeys(
   id text primary key,
   name text not null,
   rp_id text not null,
   public_key blob not null,
   sign_count integer default 0,
   transports text default '[]',
   created integer not null,
   last_used integer default 0
  );
  create table if not exists webauthn_challenges(
   id text primary key,
   kind text not null,
   zone text not null,
   rp_id text not null,
   challenge text not null,
   sid text default '',
   expires integer not null
  );
  """)

def is_ip_host(host):
 if not host:
  return True
 h = host.strip().strip('[]')
 try:
  ipaddress.ip_address(h)
  return True
 except ValueError:
  return False

def request_rp_id():
 origin = f.request.headers.get('Origin', '').rstrip('/')
 if origin:
  host = urlsplit(origin).hostname or ''
 else:
  host = urlsplit('http://' + (f.request.host or '')).hostname or ''
 return '' if is_ip_host(host) else host.lower()

def require_origin_rp():
 origin = f.request.headers.get('Origin', '').rstrip('/')
 host = urlsplit(origin).hostname or '' if origin else ''
 if not origin or not host or is_ip_host(host):
  f.abort(400)
 return origin, host.lower()

def list_passkeys(rp_id=None):
 if rp_id:
  return rows('select id,name,rp_id,created,last_used from passkeys where rp_id=? order by created desc', rp_id)
 return rows('select id,name,rp_id,created,last_used from passkeys order by created desc')

def has_passkeys(rp_id=None):
 if rp_id:
  return bool(sql('select 1 from passkeys where rp_id=? limit 1', rp_id).fetchone())
 return bool(sql('select 1 from passkeys limit 1').fetchone())

def _descriptors(rp_id):
 out = []
 for r in sql('select id,transports from passkeys where rp_id=?', rp_id).fetchall():
  try:
   raw = json.loads(r['transports'] or '[]')
  except Exception:
   raw = []
  transports = [VALID_TRANSPORTS[t] for t in raw if t in VALID_TRANSPORTS]
  out.append(PublicKeyCredentialDescriptor(id=base64url_to_bytes(r['id']), transports=transports or None))
 return out

def _save_challenge(kind, zone, rp_id, challenge_bytes, sid=''):
 now = int(time.time())
 sql('delete from webauthn_challenges where expires<=?', now)
 key = secrets.token_urlsafe(24)
 cid = digest(f'wa:{kind}:{zone}:{rp_id}:{sid}:{key}')
 sql(
  'insert into webauthn_challenges values(?,?,?,?,?,?,?)',
  cid, kind, zone, rp_id, bytes_to_base64url(challenge_bytes), sid, now + 300,
 )
 return key

def _consume_challenge(kind, zone, rp_id, key, sid=''):
 now = int(time.time())
 cid = digest(f'wa:{kind}:{zone}:{rp_id}:{sid}:{str(key or "")}')
 row = sql(
  'delete from webauthn_challenges where id=? and kind=? and zone=? and rp_id=? and sid=? and expires>? returning challenge',
  cid, kind, zone, rp_id, sid, now,
 ).fetchone()
 if not row:
  return None
 return base64url_to_bytes(row['challenge'])

def begin_register(zone, sid):
 _, rp_id = require_origin_rp()
 opts = webauthn.generate_registration_options(
  rp_id=rp_id,
  rp_name=RP_NAME,
  user_id=USER_ID,
  user_name='admin',
  user_display_name='Observe Admin',
  exclude_credentials=_descriptors(rp_id),
  authenticator_selection=AuthenticatorSelectionCriteria(
   resident_key=ResidentKeyRequirement.PREFERRED,
   user_verification=UserVerificationRequirement.REQUIRED,
  ),
 )
 key = _save_challenge('register', zone, rp_id, opts.challenge, sid)
 return dict(webauthn=json.loads(webauthn.options_to_json(opts)), challenge=key)

def complete_register(zone, sid, key, credential, name=''):
 origin, rp_id = require_origin_rp()
 label = str(name or '').strip()[:48] or '通行密钥'
 expected = _consume_challenge('register', zone, rp_id, key, sid)
 if not expected or not isinstance(credential, dict):
  f.abort(400)
 try:
  verified = webauthn.verify_registration_response(
   credential=credential,
   expected_challenge=expected,
   expected_rp_id=rp_id,
   expected_origin=origin,
   require_user_verification=True,
  )
 except Exception:
  f.abort(400)
 cred_id = bytes_to_base64url(verified.credential_id)
 raw_transports = []
 resp = credential.get('response')
 if isinstance(resp, dict) and isinstance(resp.get('transports'), list):
  raw_transports = [t for t in resp['transports'] if t in VALID_TRANSPORTS]
 now = int(time.time())
 sql(
  'insert into passkeys(id,name,rp_id,public_key,sign_count,transports,created,last_used) values(?,?,?,?,?,?,?,0)',
  cred_id, label, rp_id, verified.credential_public_key, verified.sign_count, json.dumps(raw_transports), now,
 )
 return dict(id=cred_id, name=label, rp_id=rp_id, created=now)

def begin_auth(kind, zone, sid=''):
 _, rp_id = require_origin_rp()
 allow = _descriptors(rp_id)
 if not allow:
  f.abort(400)
 opts = webauthn.generate_authentication_options(
  rp_id=rp_id,
  allow_credentials=allow,
  user_verification=UserVerificationRequirement.REQUIRED,
 )
 key = _save_challenge(kind, zone, rp_id, opts.challenge, sid)
 return dict(webauthn=json.loads(webauthn.options_to_json(opts)), challenge=key)

def complete_auth(kind, zone, key, credential, sid=''):
 origin, rp_id = require_origin_rp()
 expected = _consume_challenge(kind, zone, rp_id, key, sid)
 if not expected or not isinstance(credential, dict):
  return False
 cred_id = str(credential.get('id') or '')
 row = sql('select id,public_key,sign_count from passkeys where id=? and rp_id=?', cred_id, rp_id).fetchone()
 if not row:
  return False
 try:
  verified = webauthn.verify_authentication_response(
   credential=credential,
   expected_challenge=expected,
   expected_rp_id=rp_id,
   expected_origin=origin,
   credential_public_key=bytes(row['public_key']),
   credential_current_sign_count=int(row['sign_count']),
   require_user_verification=True,
  )
 except Exception:
  return False
 return sql('update passkeys set sign_count=?, last_used=? where id=? and rp_id=? and public_key=? and sign_count=?',
            verified.new_sign_count, int(time.time()), cred_id, rp_id, row['public_key'], row['sign_count']).rowcount == 1

def delete_passkey(cred_id):
 return sql('delete from passkeys where id=?', str(cred_id or '')).rowcount > 0
