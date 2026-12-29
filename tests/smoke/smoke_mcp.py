import smoke_config as smoke
import requests,uuid,subprocess,re
from playwright.sync_api import sync_playwright
origin=smoke.private()
pub=smoke.public()
base=origin+'/api/'
h={'Origin':origin}
def post(path='action',**kw):
 r=requests.post(base+path,json=kw,headers=h,timeout=12)
 r.raise_for_status()
 return r.json()
def read(k):return requests.get(base+'dashboard',headers=h,timeout=12).json()[k]
pw=smoke.password()
h['X-Session']=post('login',password=pw)['token']
tag=uuid.uuid4().hex[:8]
name='mcp-'+tag
slug_ro='ro-'+tag
slug_rw='rw-'+tag
p=c_ro=c_rw=wid=None
def rpc(path,key,method,params=None,rid=1):
 hdr={'Authorization':'Bearer '+key,'MCP-Protocol-Version':'2025-11-25'}
 body=dict(jsonrpc='2.0',method=method,id=rid)
 if params is not None:body['params']=params
 return requests.post(pub+path,json=body,headers=hdr,timeout=15)
try:
 post(op='project',name=name)
 p=next(v['id'] for v in read('projects') if v['name']==name)
 post(op='client',id=p,name='reader')
 post(op='client',id=p,name='operator')
 cs=[v for v in read('clients') if v['p']==p]
 c_ro=next(v['id'] for v in cs if v['name']=='reader')
 c_rw=next(v['id'] for v in cs if v['name']=='operator')
 k_ro=post(op='issue',id=c_ro)['secret']
 k_rw=post(op='issue',id=c_rw)['secret']
 post('access',op='save',id=c_ro,method='key',devices=['ecs'],links=['ecs-home'],rpm=60)
 post('access',op='save',id=c_rw,method='key',devices=['ecs'],links=[],rpm=60)
 post('business',op='create',p=p,name='notes',fields=dict(title='text',val='number'))
 post('business',op='role',p=p,name='notes',c=c_ro,role='reader')
 post('business',op='role',p=p,name='notes',c=c_rw,role='editor')
 cfg=dict(mode='manual',steps=[dict(kind='check',node='ecs',action='system',field=1),dict(kind='notify',text='mcp {x}')],
          grants={'app:'+str(c_rw):['check:ecs:system','notify']})
 wf=post('flows',op='save',p=p,name=name,config=cfg);wid=wf['id']
 post('flows',op='enable',p=p,id=wid,enabled=True)
 # Create read-only instance via Playwright UI on 375px mobile and verify 1440px desktop
 with sync_playwright() as pw_ctx:
  b=pw_ctx.chromium.launch(channel='msedge');q=b.new_page(viewport={'width':375,'height':900})
  q.set_default_timeout(15000)
  q.on('pageerror',lambda e:print('PAGEERR',str(e)[:120]))
  q.goto(origin+'/#mcp')
  q.locator('.login [type=password]').fill(pw);q.locator('.login button').click()
  q.wait_for_selector('.platform select')
  q.locator('.platform select').first.select_option(label=name)
  q.get_by_text('新建 MCP 实例',exact=True).click()
  q.get_by_placeholder('如 ops-read').fill(slug_ro)
  q.get_by_text('全选只读',exact=True).first.click()
  assert q.evaluate('document.documentElement.scrollWidth')==375
  q.get_by_text('保存实例',exact=True).click()
  q.get_by_text(slug_ro,exact=True).first.wait_for()
  q.set_viewport_size(dict(width=1440,height=950))
  assert q.evaluate('document.documentElement.scrollWidth')==1440
  q.locator('header button').last.click();q.wait_for_selector('.login');b.close()
 print('UI 375/1440 MCP authoring PASS')
 # Create rw instance via API for operator only
 rw=post('mcp-admin',op='save',p=p,slug=slug_rw,rpm=30,enabled=True,methods=['key'],
         grants={str(c_rw):['insert','rows','workflows','run','status']})
 # Public HTTPS tests
 assert requests.post(pub+'/mcp',json={'jsonrpc':'2.0','id':1,'method':'ping'},timeout=10).status_code==401
 # Reader client checks
 r_init=rpc('/mcp',k_ro,'initialize',{'protocolVersion':'2025-11-25'})
 assert r_init.status_code==200 and r_init.json()['result']['serverInfo']['name']=='observe-gateway'
 ro_names={t['name'] for t in rpc('/mcp',k_ro,'tools/list').json()['result']['tools']}
 assert slug_ro+'__devices' in ro_names and not any(n.endswith('__insert') or n.endswith('__run') for n in ro_names)
 assert rpc('/mcp/'+slug_rw,k_ro,'ping').status_code==403
 assert rpc('/mcp',k_ro,'tools/call',dict(name=slug_rw+'__run',arguments=dict(flow=wid,request_key='mcp-test-01'))).json()['error']['code']==-32602
 devs=rpc('/mcp/'+slug_ro,k_ro,'tools/call',dict(name='devices',arguments={})).json()['result']
 assert not devs['isError'] and [d['id'] for d in devs['structuredContent']['items']]==['ecs']
 # Operator client checks
 op_names={t['name'] for t in rpc('/mcp/'+slug_rw,k_rw,'tools/list').json()['result']['tools']}
 assert op_names=={'insert','rows','workflows','run','status'}
 assert rpc('/mcp/'+slug_rw,k_rw,'tools/call',dict(name='insert',arguments=dict(table='notes',record=dict(title='hi',val=42),extra=1))).json()['error']['code']==-32602
 ins=rpc('/mcp/'+slug_rw,k_rw,'tools/call',dict(name='insert',arguments=dict(table='notes',record=dict(title='hi',val=42)))).json()['result']
 assert not ins['isError'] and ins['structuredContent']['id']>=1
 rows_res=rpc('/mcp/'+slug_ro,k_ro,'tools/call',dict(name='rows',arguments=dict(table='notes',field='title',value='hi'))).json()['result']
 assert not rows_res['isError'] and rows_res['structuredContent']['total']==1
 run1=rpc('/mcp/'+slug_rw,k_rw,'tools/call',dict(name='run',arguments=dict(flow=wid,request_key='mcp-smoke-'+tag))).json()['result']
 assert not run1['isError']
 run2=rpc('/mcp/'+slug_rw,k_rw,'tools/call',dict(name='run',arguments=dict(flow=wid,request_key='mcp-smoke-'+tag))).json()['result']
 assert run2['structuredContent']['duplicate']
 st=rpc('/mcp/'+slug_rw,k_rw,'tools/call',dict(name='status',arguments=dict(run=run1['structuredContent']['id']))).json()['result']
 assert not st['isError'] and st['structuredContent']['flow']==wid
 # Rollback: disable rw instance -> MCP blocked, REST business API still 200
 post('mcp-admin',op='save',p=p,id=rw['id'],version=1,slug=slug_rw,rpm=30,enabled=False,methods=['key'],grants={})
 assert rpc('/mcp/'+slug_rw,k_rw,'ping').status_code==403
 assert requests.get(pub+'/api/v1/'+str(p)+'/tables/notes',headers={'X-API-Key':k_rw},timeout=10).status_code==200
 # Revoke reader key -> 401
 post(op='revoke',id=c_ro)
 assert rpc('/mcp/'+slug_ro,k_ro,'ping').status_code==401
 print('Public HTTPS dual-client MCP, schema validation, idempotent run, rollback and revocation PASS')
finally:
 if p:
  info=requests.get(base+'mcp-admin',params=dict(p=p),headers=h,timeout=12).json()
  for inst in info['instances']:
   v=inst['version']
   if inst['enabled']:
    post('mcp-admin',op='save',p=p,id=inst['id'],version=v,slug=inst['slug'],rpm=inst['rpm'],enabled=False,methods=inst['methods'],grants={})
    v+=1
   post('mcp-admin',op='remove',p=p,id=inst['id'],version=v)
  if wid:post('flows',op='enable',p=p,id=wid,enabled=False)
  assert re.fullmatch('mcp-[0-9a-f]{8}',name) and type(p)==int and p>1
  cleanup="""import sqlite3
p=%d
c=sqlite3.connect('/var/lib/observe-v2/platform.db')
c.execute('delete from tool_calls where p=?',(p,));c.commit()
c=sqlite3.connect('/var/lib/observe-v2/business.db')
for t in ('records','tableset'):c.execute('delete from '+t+' where p=?',(p,))
c.commit()
c=sqlite3.connect('/var/lib/observe-v2/execution.db')
for i, in c.execute('select id from workflows where p=?',(p,)):
 for t in ('traces','messages'):c.execute('delete from '+t+' where run in (select id from runs where flow=?)',(i,))
 for t in ('versions','runs','slots'):c.execute('delete from '+t+' where flow=?',(i,))
 c.execute('delete from workflows where id=?',(i,))
for t in ('results','history'):c.execute('delete from '+t+' where job in (select id from jobs where p=?)',(p,))
c.execute('delete from jobs where p=?',(p,));c.commit()
"""%p
  subprocess.run(['ssh',smoke.ssh(),'python3 -'],input=smoke.render(cleanup).encode(),check=True)
  for cid in (c_ro,c_rw):
   if cid:
    try:post(op='revoke',id=cid)
    except Exception:pass
    post(op='remove',id=cid)
  post(op='drop',id=p)
 post(op='logout')
