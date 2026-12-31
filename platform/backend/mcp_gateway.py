from repository import rollback_on_error
import observe_config as cfg_env
"""Stateless Streamable HTTP MCP, JSON responses and project-scoped instances."""
import flask as f,json,re,hashlib,time
from jsonschema import Draft7Validator
from werkzeug.exceptions import HTTPException
import access,endpoints,business,objects,execution as ex,flows,runtime

VERSIONS=('2025-11-25','2025-06-18','2025-03-26')
ORIGINS=cfg_env.ORIGINS
def spec(description,props,required=(),read=True):
 return dict(description=description,inputSchema=dict(type='object',properties=props,required=list(required),additionalProperties=False),
  annotations=dict(readOnlyHint=read,destructiveHint=False,idempotentHint=read,openWorldHint=False))
def string(n=80):return dict(type='string',minLength=1,maxLength=n)
def integer(n=2147483647):return dict(type='integer',minimum=1,maximum=n)
TOOLS={
 'devices':spec('查询获授权的设备状态与最新资源用量',{'id':string()}),
 'links':spec('查询获授权链路的延迟与丢包汇总',{'id':string()}),
 'tables':spec('列出本应用可读的数据表及字段',{}),
 'rows':spec('分页读取数据表，可按字段精确匹配',dict(table=string(40),page=integer(100000),limit=integer(20),field=string(40),value=string(2000)),['table']),
 'insert':spec('向已授权表追加一条记录',dict(table=string(40),record=dict(type='object',maxProperties=32)),['table','record'],False),
 'files':spec('列出当前应用的文件元数据与副本状态',dict(page=integer(100000))),
 'compute':spec('调用已授权且已发布的数值服务，不能提交代码',dict(flow=integer(),x=dict(type='number',minimum=-1e15,maximum=1e15)),['flow','x']),
 'workflows':spec('列出允许该应用启动的工作流',{}),
 'run':spec('启动授权工作流。重复提交同一业务请求应复用 request_key',dict(flow=integer(),request_key=dict(type='string',pattern='^[a-zA-Z0-9_-]{8,96}$')),['flow','request_key'],False),
 'status':spec('查看本应用发起的工作流状态',dict(run=integer()),['run'])
}
def init(app, _sql, _rows, _db, _log):
 global sql, rows, db, log
 sql, rows, db, log = _sql, _rows, _db, _log
 with app.app_context():
  db().executescript("""
  create table if not exists instances(id integer primary key autoincrement,p integer,slug text unique,enabled integer,rpm integer,methods text,grants text,version integer);
  create table if not exists tool_calls(t integer,p integer,instance integer,c integer,tool text,status integer,ms integer);
  create index if not exists tool_expiry on tool_calls(t);
  create index if not exists tool_limits on tool_calls(instance,c,t);
  """)
 app.add_url_rule('/api/mcp-admin','mcp_admin',admin,methods=['GET','POST'])
 for path in ('/mcp','/mcp/<slug>'):
  app.add_url_rule(path,'mcp',gateway,methods=['GET','POST','DELETE'])
@rollback_on_error(lambda:db())
def admin():
 x=f.request.json if f.request.method=='POST' else {}
 p=x.get('p') if x else f.request.args.get('p',type=int)
 if type(p)!=int or not 0<p<2**63 or not sql('select 1 from projects where id=?',p).fetchone():f.abort(404)
 if f.request.method=='GET':
  instances=rows('select * from instances where p=? order by id',p)
  for r in instances:
   for k in ['methods','grants']:r[k]=json.loads(r[k])
  return dict(instances=instances,tools={k:v['description'] for k,v in TOOLS.items()},
   calls=rows('select * from tool_calls where p=? order by rowid desc limit 60',p))
 db().execute('begin immediate')
 i=x.get('id');r=sql('select * from instances where id=? and p=?',i,p).fetchone()
 if i and (not r or r['version']!=x.get('version')):f.abort(409)
 if x.get('op')=='remove' and r:
  if r['enabled']:f.abort(409)
  sql('delete from instances where id=?',i)
 elif x.get('op')=='save':
  slug=x.get('slug');rpm=x.get('rpm');methods=x.get('methods');grants=x.get('grants')
  if not isinstance(slug,str) or not re.fullmatch('[a-z][a-z0-9-]{0,23}',slug) or type(rpm)!=int or not 1<=rpm<=600:f.abort(400)
  if not isinstance(methods,list) or not methods or not all(m in ('key','oauth','hmac') for m in methods) or not isinstance(grants,dict):f.abort(400)
  for k,v in grants.items():
   if not re.fullmatch('[1-9][0-9]{0,15}',k) or not sql('select 1 from clients where id=? and p=?',k,p).fetchone():f.abort(403)
   if not isinstance(v,list) or not all(isinstance(t,str) and t in TOOLS for t in v):f.abort(400)
  if not r:
   if sql('select 1 from instances where slug=?',slug).fetchone():f.abort(409)
   i=sql('insert into instances(p,slug,version) values(?,?,0)',p,slug).lastrowid
  elif r['slug']!=slug:f.abort(409)
  sql('update instances set enabled=?,rpm=?,methods=?,grants=?,version=version+1 where id=?',int(x.get('enabled') is True),rpm,json.dumps(methods),json.dumps(grants),i)
 else:f.abort(400)
 log('MCP '+x['op']+' #'+str(i));db().commit();return dict(id=i)
def allowed(r,c):
 if not r or not r['enabled'] or r['p']!=c['p'] or f.g.kind not in json.loads(r['methods']):return []
 return [t for t in json.loads(r['grants']).get(str(c['id']),[]) if f.g.kind!='oauth' or TOOLS[t]['annotations']['readOnlyHint']]
def invoke(t,a,c):
 p,i=c['p'],c['id'];actor='app:'+str(i)
 if t in ('devices','links'):
  items=endpoints.snapshot(endpoints.data(),access.settings(i))[t]
  return dict(items=[d for d in items if 'id' not in a or a['id']==d['id']])
 if t=='tables':
  return dict(items=[dict(name=r['name'],fields=json.loads(r['fields'])) for r in business.q("select t.name,t.fields from tableset t join roles r on r.name=t.name where t.p=? and r.c=? and role in ('reader','editor')",p,i)])
 if t in ('rows','insert'):
  role=business.q('select role from roles where c=? and name=?',i,a['table']).fetchone()
  if not role or role[0] not in ('editor','writer' if t=='insert' else 'reader'):f.abort(403)
  return business.operate(p,a['table'],'POST' if t=='insert' else 'GET',None,a.get('record'),{'limit':10,**a})
 if t=='files':
  b=business.q('select config from buckets where p=? and c=?',p,i).fetchone()
  if not b or not json.loads(b[0])['enabled']:f.abort(403)
  return dict(items=objects.listing(p,i,a.get('page',1)))
 if t=='status':
  r=ex.q('select r.id,r.flow,r.v,r.state,r.pc from runs r join workflows w on w.id=r.flow where w.p=? and r.id=? and r.actor=?',p,a['run'],actor).fetchone()
  if not r:f.abort(403)
  return dict(r)
 if t=='workflows':
  return dict(items=[w for w in ex.rows('select id,name,version from workflows where p=? and enabled=1',p) if flows.authorize(flows.config(w['id'],w['version']),actor,p)])
 if t=='run':
  ex.q('begin immediate')
  try:
   w=ex.q('select * from workflows where id=? and p=? and enabled=1',a['flow'],p).fetchone()
   if not w:f.abort(403)
   result=flows.start(w,actor,actor+':'+hashlib.sha256(a['request_key'].encode()).hexdigest())
   ex.db().commit();return result
  except Exception:
   if ex.db().in_transaction:ex.db().rollback()
   raise
 w=ex.q('select * from workflows where id=? and p=? and enabled=1',a['flow'],p).fetchone()
 if not w:f.abort(403)
 if t=='compute':
  r=runtime.active(w['id'])
  if not r or r['v']!=w['version'] or not flows.authorize(flows.config(w['id'],r['v']),actor,p):f.abort(403)
  return dict(version=r['v'],result=runtime.calculate(r['source'],a['x']))
 f.abort(403)
@rollback_on_error(lambda:db())
def gateway(slug=None):
 req=f.request
 if 'Origin' in req.headers and req.headers['Origin'] not in ORIGINS:f.abort(403)
 if req.method!='POST':return '',405,{'Allow':'POST'}
 if req.mimetype!='application/json':f.abort(415)
 if req.headers.get('MCP-Protocol-Version',VERSIONS[1]) not in VERSIONS:f.abort(400)
 try:c=access.identify()
 except HTTPException as e:
  if e.code==401:return '',401,{'WWW-Authenticate':'Bearer realm="Observe"'}
  raise
 available={}
 for r in rows('select * from instances where p=? and enabled=1',c['p']):
  if slug and r['slug']!=slug:continue
  for t in allowed(r,c):available[t if slug else r['slug']+'__'+t]=(r,t)
 if not available:f.abort(403)
 x=req.get_json(silent=True)
 rid=x.get('id') if isinstance(x,dict) else None
 def fail(code,msg):return dict(jsonrpc='2.0',id=rid,error=dict(code=code,message=msg))
 def reply(result):return dict(jsonrpc='2.0',id=rid,result=result)
 if not isinstance(x,dict) or x.get('jsonrpc')!='2.0' or not isinstance(x.get('method'),str) or ('id' in x and type(rid) not in (str,int)):
  rid=None;return fail(-32600,'Invalid request'),400
 method=x['method'];params=x.get('params',{})
 if rid is None:return '',202
 if not isinstance(params,dict):return fail(-32602,'Invalid params')
 if method=='initialize':
  ver=params.get('protocolVersion')
  return reply(dict(protocolVersion=ver if ver in VERSIONS else VERSIONS[0],capabilities={'tools':{}},serverInfo=dict(name='observe-'+(slug or 'gateway'),version='3.3.0')))
 if method=='ping':return reply({})
 if method=='tools/list':return reply(dict(tools=[dict(name=k,**TOOLS[t]) for k,(r,t) in available.items()]))
 if method!='tools/call':return fail(-32601,'Method not found')
 sql('delete from tool_calls where t<?',int(time.time())-604800)
 key=params.get('name');a=params.get('arguments',{})
 if not isinstance(key,str) or key not in available:
  sql('insert into tool_calls values(?,?,?,?,?,?,0)',int(time.time()),c['p'],0,c['id'],'denied',403)
  return fail(-32602,'Unknown or unavailable tool')
 r,t=available[key];start=time.monotonic();ts=int(time.time())
 db().execute('begin immediate')
 fresh=sql('select * from instances where id=?',r['id']).fetchone()
 if t not in allowed(fresh,c):f.abort(403)
 if sql('select count(*) from tool_calls where instance=? and c=? and t>? and status!=429',r['id'],c['id'],ts-60).fetchone()[0]>=fresh['rpm']:
  sql('insert into tool_calls values(?,?,?,?,?,?,0)',ts,c['p'],r['id'],c['id'],t,429);db().commit()
  return fail(-32029,'Rate limited'),429,{'Retry-After':'60'}
 logid=sql('insert into tool_calls values(?,?,?,?,?,?,0)',ts,c['p'],r['id'],c['id'],t,503).lastrowid
 db().commit()
 status=503
 try:
  if not Draft7Validator(TOOLS[t]['inputSchema']).is_valid(a):status=400;return fail(-32602,'Invalid tool arguments')
  output=invoke(t,a,c);text=json.dumps(output,ensure_ascii=False,allow_nan=False)
  if len(text.encode())>512000:f.abort(413)
  status=200
  return reply(dict(content=[dict(type='text',text=text)],structuredContent=output,isError=False))
 except HTTPException as err:status=err.code
 except (ValueError,OverflowError,TypeError,RecursionError):status=400
 except Exception:status=503
 finally:sql('update tool_calls set status=?,ms=? where rowid=?',status,int(1000*(time.monotonic()-start)),logid)
 return reply(dict(content=[dict(type='text',text='Tool unavailable or access denied ('+str(status)+')')],isError=True))
