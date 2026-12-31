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
  import server,execution as ex
  server.app.testing=True;c=server.app.test_client()
  c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private';h={'Origin':'http://127.0.0.1:13020'}
  assert c.get('/api/home').status_code==401
  h['X-Session']=c.post('/api/login',json={'password':'sample'},headers=h).json['token']
  # Initial aggregation (p=0 all projects, p=1 project 1)
  r0=c.get('/api/home?p=0',headers=h)
  assert r0.status_code==200
  d0=r0.json
  assert d0['projects_count']==1 and d0['storage']['tables']==1 and d0['execution']['nodes_total']==1
  assert d0['views'] is None and d0['shortcuts'] is None
  assert c.get('/api/home?p=999',headers=h).status_code==404
  # Create a second project, client, workflow, MCP instance and verify project scoping
  c.post('/api/action',json=dict(op='project',name='proj2'),headers=h)
  c.post('/api/action',json=dict(op='client',id=2,name='app2'),headers=h)
  c.post('/api/mcp-admin',json=dict(p=2,op='save',slug='p2mcp',rpm=30,enabled=True,methods=['key'],grants={}),headers=h)
  d_all=c.get('/api/home?p=0',headers=h).json
  d_p1=c.get('/api/home?p=1',headers=h).json
  d_p2=c.get('/api/home?p=2',headers=h).json
  assert d_all['projects_count']==2 and d_all['mcp']['enabled']==1
  assert d_p1['mcp']['enabled']==0 and d_p2['mcp']['enabled']==1
  assert len(d_p2['search_index']['mcp'])==1 and len(d_p1['search_index']['mcp'])==0
  # Save custom views & validation
  views=dict(active='v1',default='v1',custom=[dict(id='v1',name='自定义值班台',dense=True,blocks=[dict(id='banner',show=True,wide=True),dict(id='shortcuts',show=True,wide=True)])])
  assert c.post('/api/home',json=dict(op='save_views',value=views),headers=h).status_code==200
  assert c.get('/api/home?p=0',headers=h).json['views']['default']=='v1'
  # Reject invalid module name
  bad_views=dict(active='standard',default='standard',custom=[dict(id='v2',name='bad',dense=False,blocks=[dict(id='evil',show=True,wide=True)])])
  assert c.post('/api/home',json=dict(op='save_views',value=bad_views),headers=h).status_code==400
  # Save multi-URL shortcuts & reject XSS schemes
  sc=[dict(id='nas',name='飞牛 NAS',group='家庭',note='优先内网',timeout=1200,links=[
   dict(url='http://10.0.0.8:5666',label='内网',scope='private'),
   dict(url='https://nas.example.com',label='公网',scope='public')
  ])]
  assert c.post('/api/home',json=dict(op='save_shortcuts',value=sc),headers=h).status_code==200
  assert len(c.get('/api/home?p=0',headers=h).json['shortcuts'][0]['links'])==2
  for bad_url in ('javascript:alert(1)', 'data:text/html,hi', 'file:///etc/passwd', 'http://bad url'):
   bad_sc=[dict(id='x',name='x',group='',note='',timeout=1000,links=[dict(url=bad_url,label='',scope='auto')])]
   assert c.post('/api/home',json=dict(op='save_shortcuts',value=bad_sc),headers=h).status_code==400
  # Verify /api/prefs CRUD, validation, export/import, and reset
  pr0=c.get('/api/prefs',headers=h).json['prefs']
  assert pr0['default_page']=='#home' and pr0['theme']=='system' and pr0['refresh_sec']==30
  new_p=dict(default_page='#dashboard',theme='dark',refresh_sec=15,default_project=1,hide_footer=True,hotkey_search=False,shortcut_timeout=1500,shortcut_target='self')
  assert c.post('/api/prefs',json=dict(op='save',value=new_p),headers=h).status_code==200
  assert c.get('/api/prefs',headers=h).json['prefs']['default_page']=='#dashboard'
  assert c.post('/api/prefs',json=dict(op='save',value=dict(new_p,default_page='#evil')),headers=h).status_code==400
  assert c.post('/api/prefs',json=dict(op='save',value=dict(new_p,theme='neon')),headers=h).status_code==400
  assert c.post('/api/prefs',json=dict(op='save',value=dict(new_p,refresh_sec=999)),headers=h).status_code==400
  exp=c.post('/api/prefs',json=dict(op='export'),headers=h).json
  assert exp['prefs']['theme']=='dark' and exp['views']['default']=='v1' and len(exp['shortcuts'])==1
  assert c.post('/api/prefs',json=dict(op='reset'),headers=h).json['prefs']['default_page']=='#home'
  assert c.post('/api/prefs',json=dict(op='import',value=exp),headers=h).status_code==200
  assert c.get('/api/prefs',headers=h).json['prefs']['theme']=='dark'
  bad_imp=dict(exp,shortcuts=[dict(id='x',name='x',group='',note='',timeout=1000,links=[dict(url='javascript:alert(1)',label='',scope='auto')])])
  assert c.post('/api/prefs',json=dict(op='import',value=bad_imp),headers=h).status_code==400
  print('PASS home aggregation, project filter, multi-view persistence, multi-URL shortcuts, prefs CRUD/import/export and XSS validation')
