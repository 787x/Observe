import observe_config as cfg_env
"""Homepage aggregation API and persisted multi-view / multi-URL shortcut prefs."""
import flask as f, json, time, re, subprocess
from pathlib import Path
import threading,ssl
import business, events, execution as ex, ai_assist

MODULES = ('banner', 'todo', 'infra', 'platform', 'shortcuts', 'nav', 'activity')
VALID_PAGES = (
 '#home', '#overview', '#storage', '#wifi', '#links', '#traffic', '#events', '#settings', '#ddns',
 '#dashboard', '#projects', '#security', '#api', '#business', '#notifications', '#execution', '#workflows', '#mcp', '#services', '#prefs'
)
DEFAULT_PREFS = dict(
 default_page='#home',
 theme='system',
 refresh_sec=30,
 default_project=0,
 hide_footer=False,
 hotkey_search=True,
 shortcut_timeout=2000,
 shortcut_target='blank',
)
CERT_PATH = Path(cfg_env.env.get('OBSERVE_TLS_CERT_PATH') or '.')
_cert_lock = threading.Lock()
_cert_cache = {'t': 0, 'v': None}

def init(app, _sql, _rows, _get, _put, _log):
 global sql, rows, get, put, log
 sql, rows, get, put, log = _sql, _rows, _get, _put, _log
 app.add_url_rule('/api/home', 'home_api', endpoint, methods=['GET', 'POST'])
 app.add_url_rule('/api/prefs', 'prefs_api', prefs_endpoint, methods=['GET', 'POST'])

def cert_info():
 with _cert_lock:return _cert_info()

def _cert_info():
 now = time.time()
 if now - _cert_cache['t'] < (600 if _cert_cache['v'] else 30):
  return _cert_cache['v']
 _cert_cache['t'] = now
 info = None
 try:
  if CERT_PATH.is_file():
   raw = subprocess.check_output(['openssl', 'x509', '-enddate', '-noout', '-in', str(CERT_PATH)], timeout=2, text=True).strip()
   if raw.startswith('notAfter='):
    ts = int(ssl.cert_time_to_seconds(raw[9:]))
    info = dict(not_after=ts, days_left=round((ts - now) / 86400, 1))
 except Exception:
  info = None
 _cert_cache['v'] = info
 return info

def summary(p):
 now = int(time.time())
 day = now - 86400
 pf = (p,) if p else ()
 pw = ' where p=?' if p else ''
 pa = ' and p=?' if p else ''

 projects_count = sql('select count(*) from projects' + (' where id=?' if p else ''), *pf).fetchone()[0]
 clients_count = sql('select count(*) from clients' + pw, *pf).fetchone()[0]

 routes_total = sql('select count(*) from routes' + pw, *pf).fetchone()[0]
 routes_active = sql('select count(*) from routes where active=1' + pa, *pf).fetchone()[0]
 calls_24h = sql('select count(*) from calls where t>?' + pa, day, *pf).fetchone()[0]
 api_errors = sql('select count(*) from calls where t>? and status>=400' + pa, day, *pf).fetchone()[0]

 tables = business.q('select count(*) from tableset' + pw, *pf).fetchone()[0]
 objs = business.q('select count(*) from objects' + pw, *pf).fetchone()[0]
 staged = business.q("select count(*) from objects where state='staged'" + pa, *pf).fetchone()[0]
 damaged = business.q("select count(*) from objects where state='damaged'" + pa, *pf).fetchone()[0]

 subs = events.q('select count(*) from subscriptions' + pw, *pf).fetchone()[0]
 sub_join = ' join subscriptions s on s.id=d.sub'
 sub_where = ' and s.p=?' if p else ''
 failed_events = events.q("select count(*) from deliveries d" + sub_join + " where d.state in ('failed','retry')" + sub_where, *pf).fetchone()[0]
 failed_mail = events.q("select count(*) from mail m join inbox i on i.id=m.id join deliveries d on d.id=i.event" + sub_join + " where m.state in ('failed','retry')" + sub_where, *pf).fetchone()[0]
 pulses = events.rows('select site,ts,received from pulse')

 nodes = ex.rows('select id,name,kind,enabled,seen,healthy from nodes')
 jobs_running = ex.q("select count(*) from jobs where state in ('queued','running','retry')" + pa, *pf).fetchone()[0]
 jobs_failed = ex.q("select count(*) from jobs where state='failed' and updated>?" + pa, day, *pf).fetchone()[0]
 jobs_unknown = ex.q("select count(*) from jobs where state='unknown'" + pa, *pf).fetchone()[0]

 wf_total = ex.q('select count(*) from workflows' + pw, *pf).fetchone()[0]
 wf_enabled = ex.q('select count(*) from workflows where enabled=1' + pa, *pf).fetchone()[0]
 wf_running = ex.q("select count(*) from runs r join workflows w on w.id=r.flow where r.state in ('ready','job')" + (' and w.p=?' if p else ''), *pf).fetchone()[0]
 pending_approvals = ex.rows(
  "select r.id,r.flow,w.p,w.name,r.created,r.actor from runs r join workflows w on w.id=r.flow where r.state='approval'" + (' and w.p=?' if p else '') + " order by r.id desc limit 20",
  *pf
 )
 services_active = ex.q('select count(*) from services s join workflows w on w.id=s.flow where s.active is not null' + (' and w.p=?' if p else ''), *pf).fetchone()[0]

 mcp_total = sql('select count(*) from instances' + pw, *pf).fetchone()[0]
 mcp_enabled = sql('select count(*) from instances where enabled=1' + pa, *pf).fetchone()[0]
 mcp_calls = sql('select count(*) from tool_calls where t>?' + pa, day, *pf).fetchone()[0]
 mcp_errors = sql('select count(*) from tool_calls where t>? and status>=400' + pa, day, *pf).fetchone()[0]

 search_index = dict(
  routes=rows('select id,p,slug,active from routes' + pw + ' order by id desc limit 40', *pf),
  tables=business.rows('select p,name from tableset' + pw + ' order by name limit 40', *pf),
  workflows=ex.rows('select id,p,name,enabled from workflows' + pw + ' order by id desc limit 40', *pf),
  mcp=rows('select id,p,slug,enabled from instances' + pw + ' order by id desc limit 40', *pf),
  services=rows('select id,name,kind,target,group_name from managed_services order by readonly asc, sort_order asc limit 50'),
 )

 return dict(
  project=p,
  projects_count=projects_count,
  clients_count=clients_count,
  api=dict(total=routes_total, active=routes_active, calls_24h=calls_24h, errors_24h=api_errors),
  storage=dict(tables=tables, objects=objs, staged=staged, damaged=damaged),
  events=dict(subs=subs, failed_events=failed_events, failed_mail=failed_mail, pulses=pulses),
  execution=dict(
   nodes_total=len(nodes),
   nodes_enabled=sum(1 for n in nodes if n['enabled']),
   nodes_healthy=sum(1 for n in nodes if n['enabled'] and n['healthy']),
   nodes=nodes,
   running=jobs_running,
   failed_24h=jobs_failed,
   unknown=jobs_unknown,
   paused=bool(ex.paused()),
  ),
  workflows=dict(
   total=wf_total,
   enabled=wf_enabled,
   running=wf_running,
   pending_approvals=pending_approvals,
   services_active=services_active,
   bypass=bool(ex.q('select bypass from flow_settings').fetchone()[0]),
  ),
  mcp=dict(total=mcp_total, enabled=mcp_enabled, calls_24h=mcp_calls, errors_24h=mcp_errors),
  ai=ai_assist.health_summary(),
  cert=cert_info(),
  search_index=search_index,
 )

def validate_views(v):
 if not isinstance(v, dict): raise ValueError()
 active = str(v.get('active', 'standard'))
 default = str(v.get('default', 'standard'))
 custom = v.get('custom', [])
 if not isinstance(custom, list) or len(custom) > 8: raise ValueError()
 ids = {'standard', 'compact'}
 clean_custom = []
 for item in custom:
  if not isinstance(item, dict): raise ValueError()
  vid = item.get('id', '')
  name = str(item.get('name', '')).strip()
  if not isinstance(vid, str) or not re.fullmatch(r'[a-z0-9_-]{1,24}', vid) or vid in ids: raise ValueError()
  if not 1 <= len(name) <= 32: raise ValueError()
  dense = bool(item.get('dense', False))
  blocks = item.get('blocks', [])
  if not isinstance(blocks, list) or not 1 <= len(blocks) <= len(MODULES): raise ValueError()
  seen = set()
  clean_blocks = []
  for b in blocks:
   if not isinstance(b, dict) or b.get('id') not in MODULES or b['id'] in seen: raise ValueError()
   seen.add(b['id'])
   clean_blocks.append(dict(id=b['id'], show=bool(b.get('show', True)), wide=bool(b.get('wide', True))))
  ids.add(vid)
  clean_custom.append(dict(id=vid, name=name, dense=dense, blocks=clean_blocks))
 if active not in ids: active = 'standard'
 if default not in ids: default = 'standard'
 out = dict(active=active, default=default, custom=clean_custom)
 if len(json.dumps(out, ensure_ascii=False).encode()) > 16384: raise ValueError()
 return out

def validate_shortcuts(items):
 if not isinstance(items, list) or len(items) > 40: raise ValueError()
 clean = []
 seen = set()
 for item in items:
  if not isinstance(item, dict): raise ValueError()
  sid = str(item.get('id', '')).strip()
  name = str(item.get('name', '')).strip()
  group = str(item.get('group', '')).strip()
  note = str(item.get('note', '')).strip()
  timeout = item.get('timeout', 1200)
  links = item.get('links')
  if not re.fullmatch(r'[a-zA-Z0-9_-]{1,32}', sid) or sid in seen: raise ValueError()
  if not 1 <= len(name) <= 40 or len(group) > 24 or len(note) > 80: raise ValueError()
  if type(timeout) != int or not 300 <= timeout <= 5000: raise ValueError()
  if not isinstance(links, list) or not 1 <= len(links) <= 6: raise ValueError()
  clean_links = []
  for lnk in links:
   if not isinstance(lnk, dict): raise ValueError()
   url = str(lnk.get('url', '')).strip()
   label = str(lnk.get('label', '')).strip()
   scope = lnk.get('scope', 'auto')
   if not re.fullmatch(r'https?://[^\s<>"\']{1,500}', url): raise ValueError()
   if len(label) > 24 or scope not in ('auto', 'private', 'public'): raise ValueError()
   clean_links.append(dict(url=url, label=label, scope=scope))
  seen.add(sid)
  clean.append(dict(id=sid, name=name, group=group, note=note, timeout=timeout, links=clean_links))
 if len(json.dumps(clean, ensure_ascii=False).encode()) > 32768: raise ValueError()
 return clean

def endpoint():
 if f.request.method == 'GET':
  p = f.request.args.get('p', 0, type=int)
  if p is None or p < 0 or p >= 2**63: f.abort(400)
  if p > 0 and not sql('select 1 from projects where id=?', p).fetchone(): f.abort(404)
  out = summary(p)
  out['views'] = json.loads(get('home_views') or 'null')
  out['shortcuts'] = json.loads(get('home_shortcuts') or 'null')
  return out
 x = f.request.json
 op = x.get('op')
 try:
  if op == 'save_views':
   clean = validate_views(x.get('value'))
   put('home_views', json.dumps(clean, ensure_ascii=False))
   log('更新首页视图')
   return dict(ok=True, views=clean)
  if op == 'save_shortcuts':
   clean = validate_shortcuts(x.get('value'))
   put('home_shortcuts', json.dumps(clean, ensure_ascii=False))
   log('更新首页快捷方式')
   return dict(ok=True, shortcuts=clean)
 except ValueError:
  f.abort(400)
 f.abort(400)

def validate_prefs(v):
 if not isinstance(v, dict): raise ValueError()
 page = v.get('default_page', '#home')
 theme = v.get('theme', 'system')
 refresh = v.get('refresh_sec', 30)
 proj = v.get('default_project', 0)
 timeout = v.get('shortcut_timeout', 2000)
 target = v.get('shortcut_target', 'blank')
 if page not in VALID_PAGES: raise ValueError()
 if theme not in ('system', 'light', 'dark'): raise ValueError()
 if type(refresh) != int or refresh not in (0, 15, 30, 60): raise ValueError()
 if type(proj) != int or proj < 0 or proj >= 2**63: raise ValueError()
 if proj > 0 and not sql('select 1 from projects where id=?', proj).fetchone(): raise ValueError()
 if type(timeout) != int or not 300 <= timeout <= 5000: raise ValueError()
 if target not in ('blank', 'self'): raise ValueError()
 return dict(
  default_page=page,
  theme=theme,
  refresh_sec=refresh,
  default_project=proj,
  hide_footer=bool(v.get('hide_footer', False)),
  hotkey_search=bool(v.get('hotkey_search', True)),
  shortcut_timeout=timeout,
  shortcut_target=target,
 )

def current_prefs():
 saved = json.loads(get('user_prefs') or 'null')
 if not isinstance(saved, dict): return dict(DEFAULT_PREFS)
 return {**DEFAULT_PREFS, **saved}

def prefs_endpoint():
 if f.request.method == 'GET':
  return dict(prefs=current_prefs())
 x = f.request.json
 op = x.get('op')
 try:
  if op == 'save':
   clean = validate_prefs(x.get('value'))
   put('user_prefs', json.dumps(clean, ensure_ascii=False))
   log('更新偏好设置')
   return dict(ok=True, prefs=clean)
  if op == 'reset':
   clean = dict(DEFAULT_PREFS)
   put('user_prefs', json.dumps(clean, ensure_ascii=False))
   log('重置偏好设置')
   return dict(ok=True, prefs=clean)
  if op == 'export':
   return dict(
    version=1,
    prefs=current_prefs(),
    views=json.loads(get('home_views') or 'null'),
    shortcuts=json.loads(get('home_shortcuts') or 'null'),
   )
  if op == 'import':
   bundle = x.get('value')
   if not isinstance(bundle, dict): raise ValueError()
   clean_prefs = validate_prefs(bundle.get('prefs', DEFAULT_PREFS))
   clean_views = validate_views(bundle['views']) if bundle.get('views') is not None else None
   clean_sc = validate_shortcuts(bundle['shortcuts']) if bundle.get('shortcuts') is not None else None
   put('user_prefs', json.dumps(clean_prefs, ensure_ascii=False))
   if clean_views is not None: put('home_views', json.dumps(clean_views, ensure_ascii=False))
   if clean_sc is not None: put('home_shortcuts', json.dumps(clean_sc, ensure_ascii=False))
   log('导入控制台偏好')
   return dict(ok=True, prefs=clean_prefs, views=clean_views, shortcuts=clean_sc)
 except ValueError:
  f.abort(400)
 f.abort(400)
