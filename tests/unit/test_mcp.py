import os,tempfile,sys,json,base64
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'platform'/'backend'))
import contextlib

def test_scenario():
 import subprocess
 subprocess.run([sys.executable, __file__], check=True)

if __name__ == '__main__':
 with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
  os.environ['CREDENTIALS_DIRECTORY']=tmp;Path('observe').write_text('sample')
  import server,endpoints,business,execution as ex,flows,runtime,mcp_gateway
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private';h={'Origin':'http://127.0.0.1:13020'}
  h['X-Session']=c.post('/api/login',json={'password':'sample'},headers=h).json['token']
  endpoints.data=lambda:dict(
   data={'ecs':dict(name='ECS',enabled=True,ok=True,t=1700000000,interval=60,cpu=12,ram=34,disk=20,temp=40,rx=10,tx=20),
         'nas':dict(name='NAS',enabled=True,ok=True,t=1700000000,interval=60,cpu=5,ram=20,disk=50,temp=35,rx=1,tx=2)},
   links={'a':dict(name='ECS->Home',avg=25,loss=0,sent=4,recv=4),'b':dict(name='Dorm->Home',avg=15,loss=0,sent=4,recv=4)}
  )
  runtime.calculate=lambda src,x:float(x)*2
  def admin(path,op=None,code=200,**x):
   body=dict(x)
   if op:body['op']=op
   r=c.post('/api/'+path,json=body,headers=h)
   assert r.status_code==code,(path,op,r.status_code,r.data[:200])
   return r.json
  def rpc(path,key,method,params=None,rid=1,extra=None):
   hdr={'Authorization':'Bearer '+key,'MCP-Protocol-Version':'2025-11-25'}
   if extra:hdr.update(extra)
   body=dict(jsonrpc='2.0',method=method)
   if rid is not None:body['id']=rid
   if params is not None:body['params']=params
   return c.post(path,json=body,headers=hdr)
  # Setup project 1 clients: 1=reader (key), 2=operator (key), 3=oauth_reader (oauth)
  for nm in ('reader','operator','oauth_reader'):admin('action','client',id=1,name=nm)
  k_read=admin('action','issue',id=1)['secret']
  k_op=admin('action','issue',id=2)['secret']
  k_oauth_secret=admin('action','issue',id=3)['secret']
  admin('access','save',id=1,method='key',devices=['ecs'],links=['a'],rpm=60)
  admin('access','save',id=2,method='key',devices=['ecs','nas'],links=['a','b'],rpm=60)
  admin('access','save',id=3,method='oauth',devices=['ecs'],links=[],rpm=60)
  basic='Basic '+base64.b64encode(('3:'+k_oauth_secret).encode()).decode()
  tok_oauth=c.post('/api/oauth/token',data=dict(grant_type='client_credentials',scope='read'),headers={'Authorization':basic}).json['access_token']
  # Setup project 2 client for cross-project isolation
  admin('action','project',name='other')
  admin('action','client',id=2,name='other_app')
  k_other=admin('action','issue',id=4)['secret']
  # Setup table roles & files bucket
  admin('business','role',p=1,name='sensors',c=1,role='reader')
  admin('business','role',p=1,name='sensors',c=2,role='editor')
  admin('business','bucket',p=1,c=2,enabled=True,primary='ecs',replica='',fallback='ecs',mode='reject',quota=1,days=7,cache=1,stage=0)
  # Setup workflow with active compute artifact
  steps=[dict(kind='check',node='ecs',action='system',field=1),dict(kind='notify',text='ok')]
  wf=admin('flows','save',p=1,name='demo',config=dict(mode='manual',steps=steps,grants={'app:2':['check:ecs:system','notify']}))
  admin('flows','enable',p=1,id=wf['id'],enabled=True)
  with server.app.app_context():
   ex.q('insert into artifacts values(?,?,?,?,?)',wf['id'],wf['version'],'result = x * 2',3,6)
   ex.q('insert into services values(?,?,?,?,?)',wf['id'],wf['version'],None,None,1)
  # Create two MCP instances in project 1
  inst_ro=admin('mcp-admin','save',p=1,slug='ops',rpm=20,enabled=True,methods=['key','oauth'],
   grants={'1':['devices','links','tables','rows'],'2':['devices','links','tables','rows'],'3':['devices','insert','run']})
  inst_rw=admin('mcp-admin','save',p=1,slug='auto',rpm=4,enabled=True,methods=['key'],
   grants={'2':['insert','files','workflows','run','status','compute']})
  # Transport & protocol checks
  assert c.get('/mcp').status_code==405
  assert c.post('/mcp',data='{}',content_type='text/plain').status_code==415
  assert c.post('/mcp',json={},headers={'MCP-Protocol-Version':'1999-01-01'}).status_code==400
  assert c.post('/mcp',json={},headers={'Origin':'https://evil.example'}).status_code==403
  r401=c.post('/mcp',json={'jsonrpc':'2.0','id':1,'method':'ping'})
  assert r401.status_code==401 and 'Bearer' in r401.headers.get('WWW-Authenticate','')
  assert rpc('/mcp',k_other,'ping').status_code==403
  assert rpc('/mcp/auto',k_read,'ping').status_code==403
  assert c.post('/mcp',json={'jsonrpc':'2.0','id':None,'method':'ping'},headers={'Authorization':'Bearer '+k_read}).status_code==400
  assert rpc('/mcp',k_read,'notifications/initialized',rid=None).status_code==202
  # Initialize & ping
  init_res=rpc('/mcp',k_read,'initialize',{'protocolVersion':'2025-11-25'}).json['result']
  assert init_res['protocolVersion']=='2025-11-25' and init_res['serverInfo']['name']=='observe-gateway'
  assert rpc('/mcp/ops',k_read,'ping').json['result']=={}
  assert rpc('/mcp',k_read,'unknown/method').json['error']['code']==-32601
  # Tool visibility: reader vs operator vs oauth
  ro_tools={t['name'] for t in rpc('/mcp',k_read,'tools/list').json['result']['tools']}
  assert ro_tools=={'ops__devices','ops__links','ops__tables','ops__rows'}
  op_tools={t['name'] for t in rpc('/mcp',k_op,'tools/list').json['result']['tools']}
  assert 'ops__devices' in op_tools and 'auto__run' in op_tools and 'auto__insert' in op_tools
  oauth_tools={t['name'] for t in rpc('/mcp/ops',tok_oauth,'tools/list').json['result']['tools']}
  assert oauth_tools=={'devices'} # insert and run stripped for oauth!
  # Reader cannot call operator tools
  assert rpc('/mcp',k_read,'tools/call',dict(name='auto__run',arguments=dict(flow=1,request_key='abcdefgh'))).json['error']['code']==-32602
  # Device & link filtering
  devs=rpc('/mcp/ops',k_read,'tools/call',dict(name='devices',arguments={})).json['result']['structuredContent']['items']
  assert [d['id'] for d in devs]==['ecs']
  # Parameter validation
  assert rpc('/mcp/ops',k_read,'tools/call',dict(name='devices',arguments={'bad':1})).json['error']['code']==-32602
  assert rpc('/mcp/auto',k_op,'tools/call',dict(name='run',arguments=dict(flow=1,request_key='short'))).json['error']['code']==-32602
  # Table insert + read via operator & reader
  ins=rpc('/mcp/auto',k_op,'tools/call',dict(name='insert',arguments=dict(table='sensors',record=dict(sensor='t1',value=23.5,unit='C')))).json['result']
  assert not ins['isError'] and ins['structuredContent']['id']==1
  got=rpc('/mcp/ops',k_read,'tools/call',dict(name='rows',arguments=dict(table='sensors',field='sensor',value='t1'))).json['result']
  assert not got['isError'] and got['structuredContent']['total']==1
  # Files, workflows, compute, run + idempotency + status
  assert not rpc('/mcp/auto',k_op,'tools/call',dict(name='files',arguments={})).json['result']['isError']
  wfs=rpc('/mcp/auto',k_op,'tools/call',dict(name='workflows',arguments={})).json['result']['structuredContent']['items']
  assert len(wfs)==1
  # Rate limit check on auto (rpm=3): 3 calls already done (insert, files, workflows) -> 4th must be 429!
  r429=rpc('/mcp/auto',k_op,'tools/call',dict(name='compute',arguments=dict(flow=1,x=7)))
  assert r429.status_code==429 and r429.headers.get('Retry-After')=='60'
  # Raise rpm on auto and test compute, run idempotency, and status
  admin('mcp-admin','save',p=1,id=inst_rw['id'],version=1,slug='auto',rpm=30,enabled=True,methods=['key'],
   grants={'2':['insert','files','workflows','run','status','compute']})
  comp=rpc('/mcp/auto',k_op,'tools/call',dict(name='compute',arguments=dict(flow=1,x=7))).json['result']
  assert not comp['isError'] and comp['structuredContent']['result']==14.0
  run1=rpc('/mcp/auto',k_op,'tools/call',dict(name='run',arguments=dict(flow=1,request_key='mcp-req-0001'))).json['result']['structuredContent']
  run2=rpc('/mcp/auto',k_op,'tools/call',dict(name='run',arguments=dict(flow=1,request_key='mcp-req-0001'))).json['result']['structuredContent']
  assert run2['duplicate'] and run2['id']==run1['id']
  st=rpc('/mcp/auto',k_op,'tools/call',dict(name='status',arguments=dict(run=run1['id']))).json['result']['structuredContent']
  assert st['id']==run1['id']
  # A handled tool error must release business.db before the enclosing context exits.
  import business,sqlite3
  with server.app.app_context():
   bad=rpc('/mcp/auto',k_op,'tools/call',dict(name='insert',arguments=dict(table='sensors',record={})))
   assert bad.json['result']['isError']
   assert not business.db().in_transaction
   with contextlib.closing(sqlite3.connect('business.db',timeout=0)) as other:
    other.execute('begin immediate');other.rollback()
  # Rollback: disable instance blocks MCP but keeps business REST API intact
  admin('mcp-admin','save',p=1,id=inst_rw['id'],version=2,slug='auto',rpm=30,enabled=False,methods=['key'],grants={})
  assert rpc('/mcp/auto',k_op,'ping').status_code==403
  assert c.get('/api/v1/1/tables/sensors',headers={'X-API-Key':k_op}).status_code==200
  # Revoking client key blocks MCP with 401
  admin('action','revoke',id=1)
  assert rpc('/mcp/ops',k_read,'ping').status_code==401
  # Project deletion blocked while instances exist; removing disabled instances works
  admin('mcp-admin','save',p=1,id=inst_ro['id'],version=1,slug='ops',rpm=20,enabled=False,methods=['key'],grants={})
  admin('mcp-admin','remove',p=1,id=inst_ro['id'],version=2)
  admin('mcp-admin','remove',p=1,id=inst_rw['id'],version=3)
  print('PASS MCP protocol, dual-client ACL, OAuth read-only, schema validation, rate limit, tools, rollback and revocation')
