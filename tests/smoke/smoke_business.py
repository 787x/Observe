import smoke_config as smoke
import requests,uuid,subprocess
origin=smoke.private()
base=origin+'/api/'
h={'Origin':origin}
def post(path='action',**kw):
 r=requests.post(base+path,json=kw,headers=h,timeout=12)
 r.raise_for_status()
 return r.json()
def read(k):return requests.get(base+'dashboard',headers=h,timeout=12).json()[k]
pw=smoke.password()
h['X-Session']=post('login',password=pw)['token']
name='check-'+uuid.uuid4().hex[:10]
import os,hashlib,re,time
p=1;i=None;oid=None;row=None
data=os.urandom(65536);sha=hashlib.sha256(data).hexdigest()
url=smoke.public()+'/api/v1/1/'
try:
 post(op='client',id=1,name=name)
 i=next(v['id'] for v in read('clients') if v['name']==name)
 key=post(op='issue',id=i)['secret']
 auth={'X-API-Key':key}
 post('business',op='role',p=1,c=i,name='sensors',role='editor')
 table=url+'tables/sensors'
 r=requests.post(table,json=dict(sensor=name,value=1,unit='test'),headers=auth,timeout=12);r.raise_for_status()
 row=table+'/'+str(r.json()['id'])
 assert requests.patch(row,json={'value':3},headers=auth,timeout=12).status_code==200
 assert requests.get(row,headers=auth,timeout=12).json()['body']['value']==3
 print('HTTPS table PASS')
 post('business',op='bucket',p=1,c=i,primary='nas',replica='',fallback='ecs',mode='reject',quota=1,days=1,cache=0,stage=0,enabled=True)
 r=requests.post(url+'files',headers={**auth,'Content-Type':'application/octet-stream'},data=data,timeout=30)
 print('HTTPS upload',r.status_code)
 r.raise_for_status();out=r.json();oid=out['id']
 assert out['sha']==sha and out['state']=='ready'
 assert requests.get(url+'files/'+oid,headers=auth,timeout=20).content==data
 print('NAS checked 64 KiB PASS')
finally:
 if row:requests.delete(row,headers=auth,timeout=12).raise_for_status()
 if i:
  post(op='revoke',id=i);post(op='remove',id=i)
  assert isinstance(i,int)
  cleanup="""import sqlite3,subprocess
c=sqlite3.connect('/var/lib/observe-v2/business.db')
i=%d
for oid,sha in c.execute('select id,sha from objects where c=? and sha=?',(i,'%s')):
 subprocess.run(['ssh','-i','/etc/observe-nas-key','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile=/etc/observe-nas-hosts','__NAS__','delete',oid+'-'+sha],check=True)
 c.execute('delete from objects where id=? and c=?',(oid,i))
c.execute('delete from roles where c=?',(i,))
c.execute('delete from buckets where c=?',(i,))
c.commit()
"""%(i,sha)
  subprocess.run(['ssh',smoke.ssh(),'python3 -'],input=smoke.render(cleanup).encode(),check=True)
 post(op='logout')
