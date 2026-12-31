import os,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,objects,business
  c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private';server.app.testing=True
  h={'Origin':'http://127.0.0.1:13020'}
  def post(path='business',**args):
   r=c.post('/api/'+path,json=args,headers=h);assert r.status_code==200,(path,r.status_code)
   return r.json
  h['X-Session']=post('login',password='sample')['token']
  post('action',op='client',id=1,name='meter')
  key=post('action',op='issue',id=1)['secret'];auth={'X-API-Key':key,'X-Observe-Gateway':'external'}
  name='sensors';url='/api/v1/1/tables/sensors'
  def role(value):post(op='role',p=1,c=1,name=name,role=value)
  role('editor')
  x=dict(sensor='a',value=2,unit='C')
  assert c.post(url,json=dict(x,value=True),headers=auth).status_code==400
  item=c.post(url,json=x,headers=auth).json['id']
  link=url+'/'+str(item)
  assert c.patch(link,json=dict(value=3),headers=auth).status_code==200
  assert c.get(url+'?field=value&value=3&page=1&limit=1',headers=auth).json['total']==1
  role('reader');assert c.delete(link,headers=auth).status_code==403
  role('editor');assert c.delete(link,headers=auth).status_code==200
  post('access',op='save',id=1,method='device',devices=[],links=[],rpm=1)
  device={'X-Device-Token':post('access',op='device',id=1)['secret']}
  assert c.post(url,json=x,headers=device).status_code==200
  assert c.post(url,json=x,headers=device).status_code==429
  assert c.get(url,headers=device).status_code==403
  assert c.post(url.replace('/1/','/2/'),json=x,headers=device).status_code==403
  post('access',op='save',id=1,method='key',devices=[],links=[],rpm=60)
  print('CRUD, type, filter, permissions PASS')
  online=False;blobs={}
  def nas(op,key,data):
   assert not objects.lock.locked()
   if not online:raise IOError()
   if op=='put':blobs[key]=data
   if op=='get':return blobs[key]
   if op=='delete':blobs.pop(key,None)
  objects.nas=nas
  def policy(**kw):
   post(**{**dict(op='bucket',c=1,p=1,primary='nas',replica='',fallback='ecs',mode='stage',quota=1,days=0,cache=0,stage=1,enabled=True),**kw})
  url='/api/v1/1/files'
  def upload(data=b'abc'):return c.post(url,data=data,content_type='application/octet-stream',headers=auth)
  policy(mode='reject');assert upload().status_code==503
  policy(stage=0);assert upload().status_code==413
  policy();r=upload(b'x'*50000);assert r.json['state']=='staged'
  assert upload(b'a'*1048576).status_code==413
  policy(mode='fallback');assert upload().json['state']=='retry'
  online=True
  with server.app.app_context():
   business.q('update objects set next=1');objects.tick()
   assert business.q("select count(*) from objects where state='ready'").fetchone()[0]==2
   assert business.q('select bytes from local_usage').fetchone()[0]==0
   assert not business.q("select 1 from objects where local is not null or copies like '%ecs%'").fetchone()
  assert c.get(url+'/'+r.json['id'],headers=auth).data==b'x'*50000
  blobs[r.json['id']+'-'+r.json['sha']]=b'bad'
  assert c.get(url+'/'+r.json['id'],headers=auth).status_code==503
  policy(replica='ecs');r=upload()
  online=False;assert c.get(url+'/'+r.json['id'],headers=auth).data==b'abc'
  policy(primary='ecs',fallback='nas',days=1);r=upload()
  with server.app.app_context():
   business.q('update objects set expires=1 where id=?',r.json['id']);objects.tick()
  assert c.get(url+'/'+r.json['id'],headers=auth).status_code==404
  print('quota, staging, fallback, reject, retry, corruption, replica, retention PASS')
  policy(quota=4,stage=1)
  # Previously rejected when a single object exceeded half the stage limit.
  r=upload(b'z'*1048576);assert r.status_code==201 and r.json['state']=='staged'
  assert upload(b'x').status_code==413
  with server.app.app_context():
   online=True;business.q('update objects set next=1 where id=?',r.json['id']);objects.tick()
   assert business.q('select state from objects where id=?',r.json['id']).fetchone()[0]=='ready'
  policy(quota=4,cache=1)
  r=upload(b'cache');url2=url+'/'+r.json['id']
  online=False
  assert c.get(url2,headers=auth).data==b'cache'
  with server.app.app_context():
   business.q('update objects set hot=1 where id=?',r.json['id']);objects.tick()
  assert c.get(url2,headers=auth).status_code==503
  online=True
  with server.app.app_context():
   business.q('update objects set next=1 where id=?',r.json['id']);objects.tick()
  assert c.get(url2,headers=auth).data==b'cache'
  assert c.get(url+'?page=2',headers=auth).json['items']==[]
  assert c.get('/api/business?p=1',headers=h).json['usage']['1']['used']>0
  post('access',op='save',id=1,method='key',devices=[],links=[],rpm=1)
  assert c.get(url,headers=auth).status_code==429
  print('boundary, overflow, cache expiry, paging PASS')
  import repository,io
  with server.app.app_context():
   out=io.StringIO();repository.export_tables(business.db(),out)
   dest=repository.connect(':memory:')
   for t in ['tableset','records']:dest.execute(business.q("select sql from sqlite_master where type='table' and name=?",t).fetchone()[0])
   repository.restore_empty(dest,io.StringIO(out.getvalue()))
   copy=io.StringIO();repository.export_tables(dest,copy);assert copy.getvalue()==out.getvalue()
   assert key not in out.getvalue()
  print('portable schema and rows PASS')
  from werkzeug.exceptions import BadRequest
  import sqlite3
  with server.app.app_context():
   try:business.operate(1,'sensors','POST',None,{}, {})
   except BadRequest:pass
   else:raise AssertionError()
   assert not business.db().in_transaction
   with contextlib.closing(sqlite3.connect('business.db',timeout=0)) as second:
    second.execute('begin immediate');second.rollback()
  post(op='s3',p=1,bucket='unit-test',region='us-east-1',access='demo',secret='unit-secret')
  with server.app.app_context():
   raw=business.q('select config from cloud').fetchone()[0]
   assert raw.startswith('sealed:v1:') and 'unit-secret' not in raw
  post('action',op='revoke',id=1)
  assert post('action',op='remove_preview',id=1)['files']>=0
  post('action',op='remove',id=1)
  with server.app.app_context():
   assert not business.q('select 1 from objects where c=1 and (expires!=1 or local is not null)').fetchone()
   assert not business.q('select 1 from buckets where c=1').fetchone()
