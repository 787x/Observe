"""Project tables. Keep business storage separate from login and monitoring state."""
import flask as f,repository,json,time,re,math,access,objects
def db():
 if 'business' not in f.g:
  f.g.business=repository.connect()
 return f.g.business
def q(s,*args):return db().execute(s,args)
def rows(s,*args):return [dict(r) for r in q(s,*args)]
def close(err):
 if 'business' in f.g:f.g.business.close()
def init(app, _sql, _log):
 global sql, log
 sql, log = _sql, _log
 app.teardown_appcontext(close)
 with app.app_context():
  db().executescript("""
  pragma journal_mode=wal;
  create table if not exists tableset(p integer,name text,fields text,primary key(p,name));
  create table if not exists records(id integer primary key autoincrement,p integer,name text,t integer,body text);
  create index if not exists idx_records on records(p,name,id);
  create table if not exists roles(c integer,name text,role text,primary key(c,name));
  """)
  q('insert or ignore into tableset values(1,?,?)','sensors',json.dumps(dict(sensor='text',value='number',unit='text')))
  objects.init(app,q,db,rows,sql,log)
 app.add_url_rule('/api/business','business',admin,methods=['GET','POST'])
 app.add_url_rule('/api/v1/<int:p>/tables/<name>','data_rows',data_rows,methods=['GET','POST'])
 app.add_url_rule('/api/v1/<int:p>/tables/<name>/<int:key>','data_rows',data_rows,methods=['GET','PATCH','DELETE'])
def check_project(p):
 if type(p)!=int or not 0<p<2**63 or not sql('select 1 from projects where id=?',p).fetchone():f.abort(404)
def occupied(p):
 return q('select 1 from tableset where p=?',p).fetchone() or q('select 1 from objects where p=?',p).fetchone()
def admin():
 req=f.request
 if req.method=='GET':
  p=req.args.get('p',type=int);check_project(p)
  return dict(tables=[dict(name=r['name'],fields=json.loads(r['fields'])) for r in q('select * from tableset where p=?',p)],
    roles=[r for r in rows('select * from roles') if sql('select 1 from clients where p=? and id=?',p,r['c']).fetchone()],**objects.info(p))
 x=req.json;p=x.get('p');check_project(p);op=x.get('op');name=x.get('name','')
 if op=='create':
  fields=x.get('fields')
  if not re.fullmatch('[a-z][a-z0-9_]{0,39}',name) or not isinstance(fields,dict) or not 1<=len(fields)<=32:f.abort(400)
  for k,v in fields.items():
   if not re.fullmatch('[a-z][a-z0-9_]{0,39}',k) or v not in ('text','number','bool') or k in ('id','created'):f.abort(400)
  if not q('insert or ignore into tableset values(?,?,?)',p,name,json.dumps(fields)).rowcount:f.abort(409)
 elif op=='role':
  client=x.get('c');role=x.get('role')
  if not sql('select 1 from clients where id=? and p=?',client,p).fetchone() or role not in ('off','reader','writer','editor'):f.abort(400)
  fields_for(p,name)
  q('insert or replace into roles values(?,?,?)',client,name,role)
 elif op in ('list','add','edit','delete'):
  return operate(p,name,dict(list='GET',add='POST',edit='PATCH',delete='DELETE')[op],x.get('id'),x.get('body'),x)
 else:return objects.admin(x)
 log('数据表 '+op+' #'+str(p)+' '+name)
 return dict(ok=True)
def fields_for(p,name):
 r=q('select fields from tableset where p=? and name=?',p,name).fetchone()
 if not r:f.abort(404)
 return json.loads(r[0])
def data_rows(p,name,key=None):
 c=access.identify()
 if p!=c['p']:f.abort(403)
 r=q('select role from roles where c=? and name=?',c['id'],name).fetchone()
 method=f.request.method
 if method=='HEAD':method='GET'
 if not r or method not in dict(reader=['GET'],writer=['POST'],editor=['GET','POST','PATCH','DELETE'],off=[])[r[0]]:f.abort(403)
 if f.g.kind=='oauth' and method!='GET':f.abort(403)
 if f.g.kind=='device' and method!='POST':f.abort(403)
 access.client_budget(c)
 body=f.request.get_json(silent=True) if method in ('POST','PATCH') else None
 return operate(p,name,method,key,body,f.request.args)
def validate(fields,x):
 if not isinstance(x,dict) or set(x)!=set(fields):f.abort(400)
 for k,v in x.items():
  if fields[k]=='number' and (type(v) not in (int,float) or abs(v)>1e100 or not math.isfinite(v)):f.abort(400)
  if fields[k]=='text' and (not isinstance(v,str) or len(v)>2000):f.abort(400)
  if fields[k]=='bool' and type(v)!=bool:f.abort(400)
 if len(json.dumps(x,ensure_ascii=False).encode())>24000:f.abort(400)
@repository.rollback_on_error(lambda:db())
def operate(p,name,method,key,body,params):
 fields=fields_for(p,name)
 if method!='GET':q('begin immediate')
 if key is not None:
  if type(key)!=int or not 0<key<2**63:f.abort(400)
  row=q('select * from records where id=? and p=? and name=?',key,p,name).fetchone()
  if not row:f.abort(404)
  if method=='GET':return dict(id=key,created=row['t'],body=json.loads(row['body']))
 if method=='GET':
  try:limit=int(params.get('limit',25));page=int(params.get('page',1))
  except (ValueError,TypeError):f.abort(400)
  if not 1<=limit<=100 or not 1<=page<=100000:f.abort(400)
  cond='p=? and name=?';args=[p,name]
  k=params.get('field')
  if k:
   if k not in fields:f.abort(400)
   value=params.get('value','')
   if fields[k]=='number':
    try:value=float(value)
    except (TypeError,ValueError):f.abort(400)
   if fields[k]=='bool':
    if value not in ('true','false'):f.abort(400)
    value=value=='true'
   cond+=' and json_extract(body,?)=?';args+=['$.'+k,value]
  total=q('select count(*) from records where '+cond,*args).fetchone()[0]
  return dict(total=total,items=[dict(id=r['id'],created=r['t'],body=json.loads(r['body'])) for r in q('select * from records where '+cond+' order by id desc limit ? offset ?',*args,limit,(page-1)*limit)])
 if method=='DELETE' and key is not None:q('delete from records where id=?',key)
 elif method=='PATCH' and key is not None and isinstance(body,dict):
  x={**json.loads(row['body']),**body};validate(fields,x)
  q('update records set body=? where id=?',json.dumps(x),key)
 elif method=='POST' and key is None:
  validate(fields,body)
  key=q('insert into records(p,name,t,body) values(?,?,?,?)',p,name,int(time.time()),json.dumps(body)).lastrowid
 else:f.abort(400)
 db().commit()
 log('数据 '+method+' #'+str(p)+' '+name+' / '+str(key))
 return dict(id=key)
