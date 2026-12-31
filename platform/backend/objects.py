import observe_config as cfg_env
"""Opaque file objects with checked copies. No user filenames enter storage paths."""
import json,os,subprocess,hashlib,uuid,threading,time,re,io
from pathlib import Path
import flask as f,access,vault
MAX=8388608
lock=threading.Lock()
busy=set()

def claim(key):
 with lock:
  if key in busy:return False
  busy.add(key)
  return True

def release(key):
 with lock:busy.discard(key)

def remove_owner(client):
 with lock,db():
  q('begin immediate')
  q('delete from roles where c=?',client)
  q('delete from buckets where c=?',client)
  # Retain remote deletion metadata until storage confirms deletion.
  q("update objects set expires=1,next=1,local=null,hot=0,state='expired' where c=?",client)
  for row in rows("select id from objects where c=? and copies in ('[]','[\"ecs\"]')",client):
   if row['id'] not in busy:q('delete from objects where id=?',row['id'])

stores=('ecs','nas','s3')
def init(app,query,database,allrows,platform,audit):
 global q,db,rows,sql,log
 q,db,rows,sql,log=query,database,allrows,platform,audit
 db().executescript("""
 create table if not exists buckets(c integer primary key,p integer,config text);
 create table if not exists objects(id text primary key,p integer,c integer,size integer,sha text,t integer,expires integer,policy text,copies text,state text,tries integer,next integer,local blob,hot integer);
 create index if not exists by_owner on objects(c,t);
 create table if not exists local_usage(id integer primary key,bytes integer);
 insert or replace into local_usage select 1,coalesce(sum(length(local)),0) from objects;
 create trigger if not exists object_add after insert on objects begin
  update local_usage set bytes=bytes+coalesce(length(new.local),0) where id=1;
 end;
 create trigger if not exists object_remove after delete on objects begin
  update local_usage set bytes=bytes-coalesce(length(old.local),0) where id=1;
 end;
 create trigger if not exists object_cache after update of local on objects begin
  update local_usage set bytes=bytes+coalesce(length(new.local),0)-coalesce(length(old.local),0) where id=1;
 end;
 create table if not exists cloud(id integer primary key,config text);
 """)
 vault.migrate(db(),'cloud')
 app.add_url_rule('/api/v1/<int:p>/files','files',files,methods=['POST','GET'])
 app.add_url_rule('/api/v1/<int:p>/files/<key>','files',files,methods=['GET'])
 app.add_url_rule('/api/object/<key>','download',download)
 if os.getenv('OBSERVE_WORKERS')=='1':
  threading.Thread(target=worker,args=(app,),daemon=True).start()
def checksum(data):return hashlib.sha256(data).hexdigest()
def nas(op,key,data):
 if not cfg_env.NAS:raise IOError('NAS disabled')
 root=os.environ['CREDENTIALS_DIRECTORY']
 cmd=['ssh','-F','/dev/null','-i',root+'/nas-key','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+root+'/nas-hosts','-o','ConnectTimeout=4','--',cfg_env.NAS,op,key]
 r=subprocess.run(cmd,input=data or b'',stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,check=True)
 if op=='put' and r.stdout.strip()!=key[33:].encode():raise IOError()
 return r.stdout
def cloud(op,key,data):
 import boto3,botocore.config
 config=json.loads(vault.reveal(q('select config from cloud where id=1').fetchone()[0],'cloud:1'))
 s=boto3.client('s3',region_name=config['region'],aws_access_key_id=config['access'],aws_secret_access_key=config['secret'],config=botocore.config.Config(connect_timeout=3,read_timeout=6,retries={'max_attempts':0}))
 args=dict(Bucket=config['bucket'],Key='observe/'+key)
 if op=='delete':return s.delete_object(**args)
 if op=='put':s.put_object(**args,Body=data)
 return s.get_object(**args)['Body'].read(MAX+1)
def remote(store,op,r,data=None):
 key=r['id']+'-'+r['sha']
 out=(nas if store=='nas' else cloud)(op,key,data)
 if op=='get' or (op=='put' and store=='s3'):
  if checksum(out)!=r['sha']:raise IOError()
 return out
def info(p):
 return dict(s3=bool(q('select 1 from cloud').fetchone()),buckets={r['c']:json.loads(r['config']) for r in q('select * from buckets where p=?',p)},objects=listing(p,page=max(1,min(100000,f.request.args.get('page',1,type=int)))),usage={r['c']:dict(r) for r in q("select c,count(*) as count,sum(size) as used,sum(case when state='staged' then size else 0 end) as staged,sum(case when hot>0 then size else 0 end) as cached from objects where p=? group by c",p)})
def listing(p,c=None,page=1):
 return rows("select id,c,size,sha,t,expires,copies,state,tries,next,hot from objects where p=? and (? is null or c=?) order by t desc,id desc limit 100 offset ?",p,c,c,(page-1)*100)
def admin(x):
 p=x['p'];c=x.get('c')
 with lock:
  if x['op']=='s3':
   if q('select 1 from objects where policy like ?', '%"s3"%').fetchone():f.abort(409)
   if not re.fullmatch('[a-z0-9][a-z0-9-]{1,61}[a-z0-9]',x.get('bucket','')) or not re.fullmatch('[a-z]{2}(-[a-z]+){1,2}-[0-9]',x.get('region','')) or not x.get('secret') or not x.get('access'):f.abort(400)
   q('insert or replace into cloud values(1,?)',vault.seal(json.dumps({k:x[k] for k in ['access','secret','region','bucket']}),'cloud:1'))
  elif x['op']=='bucket':
   if not sql('select 1 from clients where id=? and p=?',c,p).fetchone():f.abort(403)
   cfg={k:x.get(k) for k in ['primary','replica','fallback','mode','quota','days','cache','stage','enabled']}
   if cfg['primary'] not in stores or cfg['replica'] not in (*stores,'') or cfg['fallback'] not in stores or cfg['mode'] not in ['stage','fallback','reject'] or type(cfg['enabled'])!=bool:f.abort(400)
   if cfg['primary']==cfg['replica'] or cfg['mode']=='fallback' and cfg['fallback']==cfg['primary']:f.abort(400)
   for k,low,high in [('quota',1,2048),('days',0,3650),('cache',0,1440),('stage',0,512)]:
    if type(cfg[k])!=int or not low<=cfg[k]<=high:f.abort(400)
   if 's3' in cfg.values() and not q('select 1 from cloud').fetchone():f.abort(400)
   q('insert or replace into buckets values(?,?,?)',c,p,json.dumps(cfg))
  elif x['op']=='sync':
   key=x.get('id')
   if not isinstance(key,str):f.abort(400)
   if key in busy:f.abort(409)
   busy.add(key)
  else:f.abort(400)
 if x['op']=='sync':
  try:
   r=q('select * from objects where p=? and id=?',p,key).fetchone()
   if not r:f.abort(404)
   if r['expires'] and r['expires']<=time.time():f.abort(410)
   sync(r)
  finally:release(key)
 log('文件配置 '+x['op']+' #'+str(p))
 return dict(ok=True)
def valid(r):
 if r['local'] is not None and checksum(r['local'])==r['sha']:return r['local']
 for k in json.loads(r['copies']):
  if k=='ecs':continue
  try:return remote(k,'get',r)
  except Exception:continue
 return None
def sync(r,new=False):
 cfg=json.loads(r['policy']);copies=json.loads(r['copies']);data=valid(r)
 targets=[s for s in [cfg['primary'],cfg['replica']] if s]
 def write(store):
  if store in copies:return True
  try:
   if store!='ecs':remote(store,'put',r,data)
   copies.append(store);return True
  except Exception:return False
 if data is None:
  q("update objects set state='damaged',tries=tries+1,next=? where id=?",int(time.time())+600,r['id'])
  return
 if not write(targets[0]) and new:
  if cfg['mode']=='reject' or cfg['mode']=='fallback' and not write(cfg['fallback']):
   q('delete from objects where id=?',r['id']);f.abort(503)
  if cfg['mode']=='stage':
   used=q("select coalesce(sum(size),0) from objects where c=? and state='staged'",r['c']).fetchone()[0]
   if used>cfg['stage']*1048576:
    q('delete from objects where id=?',r['id']);f.abort(413)
 for k in targets[1:]:write(k)
 done=all(k in copies for k in targets)
 if done and 'ecs' in copies and 'ecs' not in targets:
  # Only release the staging copy after reading back a verified remote target.
  try:remote(targets[0],'get',r)
  except Exception:
   copies.remove(targets[0]);done=False
  else:copies.remove('ecs')
 state='ready' if done else 'staged' if not copies else 'retry'
 hot=int(time.time())+60*cfg['cache'] if cfg['cache'] and 'ecs' not in copies and done else 0
 retry_at=0 if done else int(time.time())+min(3600,60*2**min(6,r['tries']))
 local=data if hot or not done or 'ecs' in copies else None
 # An owner can be removed during remote I/O. Preserve the deletion marker.
 if not q('update objects set copies=?,state=?,tries=tries+?,next=?,local=?,hot=? where id=? and expires=?',
          json.dumps(copies),state,int(not done),retry_at,local,hot,r['id'],r['expires']).rowcount:
  q("update objects set copies=?,next=1 where id=? and state='expired'",json.dumps(copies),r['id'])
def files(p,key=None):
 c=access.identify()
 if c['p']!=p:f.abort(403)
 i=c['id']
 b=q('select config from buckets where c=? and p=?',i,p).fetchone()
 if not b or not json.loads(b[0])['enabled']:f.abort(403)
 if f.request.method!='POST' and f.g.kind=='device':f.abort(403)
 if f.request.method=='POST' and f.g.kind=='oauth':f.abort(403)
 access.client_budget(c)
 if f.request.method!='POST':
  if key:return download(key,i)
  page=f.request.args.get('page',1,type=int)
  if not 1<=page<=100000:f.abort(400)
  return dict(items=listing(p,i,page),page=page)
 if f.request.mimetype!='application/octet-stream':f.abort(415)
 data=f.request.get_data()
 if not data or len(data)>MAX:f.abort(413)
 with lock:
  current=q('select config from buckets where c=? and p=?',i,p).fetchone()
  if not current or current[0]!=b[0]:f.abort(409)
  cfg=json.loads(b[0])
  if q('select coalesce(sum(size),0) from objects where c=?',i).fetchone()[0]+len(data)>cfg['quota']*1048576:f.abort(413)
  if q('select bytes from local_usage where id=1').fetchone()[0]+len(data)>4096*1048576:f.abort(507)
  key=uuid.uuid4().hex;t=int(time.time())
  q("insert into objects values(?,?,?,?,?,?,?,?,'[]','staged',0,?,?,0)",key,p,i,len(data),checksum(data),t,t+86400*cfg['days'] if cfg['days'] else 0,b[0],t+60,data)
  busy.add(key)
  reserved=q('select * from objects where id=?',key).fetchone()
 try:
  sync(reserved,True)
  log('上传对象 #'+str(i)+' '+key)
  return dict(q('select id,size,sha,state,copies from objects where id=?',key).fetchone()),201
 finally:release(key)
def download(key,owner=None):
 r=q('select * from objects where id=?',key).fetchone()
 if not r or owner is not None and r['c']!=owner:f.abort(404)
 if r['expires'] and r['expires']<=time.time():f.abort(410)
 data=valid(r)
 if data is None:
  q("update objects set state='damaged',tries=tries+1,next=? where id=?",int(time.time())+60,key)
  f.abort(503)
 cfg=json.loads(r['policy'])
 if not r['local'] and cfg['cache'] and r['state']=='ready':
  with lock:
   q('update objects set local=?,hot=? where id=? and local is null and (expires=0 or expires>?) and (select bytes from local_usage where id=1)+?<=?',
     data,int(time.time())+60*cfg['cache'],key,int(time.time()),len(data),4096*1048576)
 return f.send_file(io.BytesIO(data),as_attachment=True,download_name=key+'.bin',mimetype='application/octet-stream')
def tick():
 now=int(time.time())
 q('update objects set local=null,hot=0 where hot>0 and hot<=?',now)
 for item in rows('select id from objects where next<=? and (next>0 or (expires>0 and expires<=?)) order by next limit 6',now,now):
  key=item['id']
  if not claim(key):continue
  try:
   r=q('select * from objects where id=? and next<=?',key,now).fetchone()
   if not r:continue
   if r['expires'] and r['expires']<=now:
    try:
     for k in json.loads(r['copies']):
      if k!='ecs':remote(k,'delete',r)
     q('delete from objects where id=?',key)
    except Exception:q("update objects set state='expired',next=? where id=?",now+600,key)
   elif r['next']:sync(r)
  except Exception as exc:f.current_app.logger.warning('storage item: %s',type(exc).__name__)
  finally:release(key)
def worker(app):
 while True:
  time.sleep(30)
  if Path('pause-sync').exists():continue
  try:
   with app.app_context():tick()
  except Exception:app.logger.exception('storage worker')
