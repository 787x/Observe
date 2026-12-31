from repository import rollback_on_error
import observe_config as cfg_env
import security
import flask as f,time,json,re,extensions,access
FIELDS={'devices':['id','missing','online','paused','scheduled_off','sample','cpu','ram','disk','temperature','rx','tx'],'links':['id','avg','loss','count','received']}
FIELDS.update({k:v[0] for k,v in extensions.SOURCES.items()})
def init(app, _sql, _rows, _db, _digest, _data, _log):
 global sql, rows, db, digest, data, log
 sql, rows, db, digest, data, log = _sql, _rows, _db, _digest, _data, _log
 with app.app_context():
  db().executescript("""
  create table if not exists routes(id integer primary key autoincrement,p integer,slug text,version integer,source text,fields text,clients text,rpm integer,active integer,unique(p,slug));
  create table if not exists revisions(route integer,v integer,config text,primary key(route,v));
  create table if not exists calls(t integer,p integer,route integer,client integer,status integer,ms integer);
  create index if not exists calls_time on calls(t);
  """)
  if 'options' not in [x[1] for x in sql('pragma table_info(routes)')]:sql("alter table routes add column options text default '{}'")
  sql('create index if not exists call_limit on calls(route,client,t)')
 app.add_url_rule('/api/catalog','catalog',catalog)
 app.add_url_rule('/api/catalog','manage',manage,methods=['POST'])
 app.add_url_rule('/api/v1/<int:project>/<slug>','query',query,methods=['GET'])
def catalog():
 return dict(max_rpm=cfg_env.limit('MAX_RPM',600,60000),permissions={r[0]:access.settings(r[0]) for r in sql("select id from clients")},fields=FIELDS,routes=rows('select * from routes order by id desc'),calls=rows('select * from calls order by rowid desc limit 60'))
@rollback_on_error(lambda:db())
def manage():
 x=f.request.json;op=x.get('op')
 if op=='preview':
  r=sql('select * from routes where id=?',x.get('id')).fetchone()
  if not r:f.abort(404)
  return execute(r,x.get('filter',''))
 db().execute('begin immediate')
 r=sql('select * from routes where id=?',x.get('id')).fetchone()
 if op in ('rollback','delete') and (not r or r['version']!=x.get('version')):f.abort(409)
 if op=='delete':
  if r['active']:f.abort(409)
  sql('delete from revisions where route=?',r['id'])
  sql('delete from routes where id=?',r['id'])
  log('删除接口 '+r['slug']);db().commit();return dict(ok=True)
 if op=='rollback' and r:
  prev=sql('select config from revisions where route=? and v=?',r['id'],r['version']-1).fetchone()
  if not prev:f.abort(409)
  x=json.loads(prev[0])
 elif op!='save':f.abort(400)
 try:
  p=int(x['p']);slug=x['slug'];src=x['source'];keys=x['fields'];clients=list(set(map(int,x['clients'])));rpm=int(x['rpm'])
  if not re.fullmatch('[a-z][a-z0-9-]{0,47}',slug) or not 1<=rpm<=cfg_env.limit('MAX_RPM',600,60000) or not keys or not isinstance(keys,list) or not set(keys)<=set(FIELDS[src]):f.abort(400)
 except (KeyError,ValueError,TypeError):f.abort(400)
 opts=x.get('options',{})
 if not isinstance(opts,dict):f.abort(400)
 aliases=opts.get('aliases',{})
 if not isinstance(aliases,dict) or not all(isinstance(v,str) and re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,47}',v) for v in aliases.values()) or len({aliases.get(k,k) for k in keys})!=len(keys):f.abort(400)
 if opts.get('anonymous') is True:
  if not isinstance(opts.get('ids'),list) or not opts['ids'] or not all(isinstance(i,str) for i in opts['ids']):f.abort(400)
 x['options']=opts
 if not isinstance(x.get('active'),bool):f.abort(400)
 if not sql('select 1 from projects where id=?',p).fetchone():f.abort(400)
 if any(not sql('select 1 from clients where id=? and p=?',i,p).fetchone() for i in clients):f.abort(400)
 if r:
  if p!=r['p'] or slug!=r['slug']:f.abort(409)
  if op=='save' and x.get('version')!=r['version']:f.abort(409)
  ident=r['id'];v=r['version']+1
 else:
  if x.get('id') or sql('select 1 from routes where p=? and slug=?',p,slug).fetchone():f.abort(409)
  ident=sql('insert into routes(p,slug) values(?,?)',p,slug).lastrowid;v=1
 sql('update routes set version=?,source=?,fields=?,clients=?,rpm=?,active=? where id=?',v,src,json.dumps(keys),json.dumps(clients),rpm,int(x.get('active') is True),ident)
 sql('update routes set options=? where id=?',json.dumps(opts),ident)
 sql('insert into revisions values(?,?,?)',ident,v,json.dumps({k:x[k] for k in ['p','slug','source','fields','clients','rpm','active','options']}))
 log('接口 '+slug+' v'+str(v));db().commit()
 return dict(id=ident,version=v)
def snapshot(a,cfg):
 out={'devices':[],'links':[]}
 for k,d in a['data'].items():
  if cfg is not None and k not in cfg['devices']:continue
  step=d.get('effective_interval') or d.get('interval',60)
  missing=not d.get('ok') or not d.get('t') or time.time()-d['t']>=max(150,step*2+30)
  out['devices'].append(dict(id=k,missing=bool(missing),paused=not d.get('enabled'),scheduled_off=bool(d.get('scheduled_off')),online=bool(not missing and d.get('enabled')),sample=d.get('t'),cpu=d.get('busy'),ram=d.get('ram'),disk=d.get('used'),temperature=d.get('hot'),rx=d.get('rx'),tx=d.get('tx')))
 for k,d in a.get('links',{}).items():
  if cfg is None or k in cfg['links']:out['links'].append(dict(id=k,**{field:d.get(field) for field in FIELDS['links'][1:]}))
 return out
def execute(r,filter_id,cfg=None):
 snap=snapshot(data(),cfg);source=r['source']
 items=extensions.SOURCES[source][1](snap) if source in extensions.SOURCES else snap[source]
 keys=json.loads(r['fields']);aliases=json.loads(r['options']).get('aliases',{})
 return dict(version=r['version'],items=[{aliases.get(k,k):item.get(k) for k in keys} for item in items if not filter_id or item.get('id')==filter_id])
@rollback_on_error(lambda:db())
def reserve(project,route,i,rpm):
 t=int(time.time())
 db().execute('begin immediate')
 if sql('select count(*) from calls where route=? and client=? and t>? and status in (102,200,503)',route,i,t-60).fetchone()[0]>=rpm:
  db().rollback();f.abort(429)
 f.g.call=sql('insert into calls values(?,?,?,?,102,0)',t,project,route,i).lastrowid
 sql('delete from calls where t<?',t-604800);db().commit()
def query(project,slug):
 f.g.audit=(time.monotonic(),project if project and 0<project<2**63 else 0,0)
 if not project or project<1 or project>=2**63:f.abort(400)
 r=sql('select * from routes where p=? and slug=?',project,slug).fetchone() if slug else None
 rid=r['id'] if r else 0
 f.g.audit=(time.monotonic(),project,rid)
 opts=json.loads(r['options']) if r else {}
 if opts.get('anonymous') is True and not any(f.request.headers.get(k) for k in ['Authorization','X-API-Key','X-Device-Token']):
  i=-1-int(digest(security.source_ip())[:15],16);cfg=dict(devices=opts['ids'] if r['source']!='links' else [],links=opts['ids'] if r['source']=='links' else [])
 else:
  c=access.identify(rid,r['version'] if r else 0);i=c['id'];cfg=access.settings(i)
  if f.g.kind=='device' and cfg.get('device_read') is not True:f.abort(403)
  if slug:
   if not r or c['p']!=project or i not in json.loads(r['clients']):f.abort(403)
  elif c['scope']!='status' or (project!=c['p'] and not sql('select 1 from grants where client=? and project=?',i,project).fetchone()):f.abort(403)
 if r and not r['active']:f.abort(404)
 if set(f.request.args)-({'id'} if slug else {'project'}):f.abort(400)
 reserve(project,rid,i,r['rpm'] if r else cfg['rpm'])
 if slug:return execute(r,f.request.args.get('id'),cfg)
 import server
 return dict(project=project,devices=[{k:d[k] for k in ('id','online','sample','missing')} for d in snapshot(server.data(),cfg)['devices']])
def audit(response):
 if hasattr(f.g,'audit'):
  start,p,r=f.g.audit;ms=int((time.monotonic()-start)*1000)
  if hasattr(f.g,'call'):sql('update calls set status=?,ms=? where rowid=?',response.status_code,ms,f.g.call)
  else:
   t=int(time.time());i=getattr(f.g,'client',0)
   sql('delete from calls where t<?',t-604800)
   if not i:return response
   if not sql('select 1 from calls where t=? and route=? and client=? and status=? and p=?',t,r,i,response.status_code,p).fetchone():
    sql('insert into calls values(?,?,?,?,?,?)',t,p,r,i,response.status_code,ms)
 return response
