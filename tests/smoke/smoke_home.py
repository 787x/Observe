import smoke_config as smoke
import requests,subprocess
from playwright.sync_api import sync_playwright

origin=smoke.private()
base=origin+'/api/'
h={'Origin':origin}
pw=smoke.password()
h['X-Session']=requests.post(base+'login',json={'password':pw},headers=h,timeout=12).json()['token']
orig_home=requests.get(base+'home?p=0',headers=h,timeout=12).json()
orig_views=orig_home['views']
orig_shortcuts=orig_home['shortcuts']
orig_prefs=requests.get(base+'prefs',headers=h,timeout=12).json()['prefs']

try:
 with sync_playwright() as p:
  b=p.chromium.launch(channel='msedge')
  ctx=b.new_context(viewport={'width':1440,'height':950})
  q=ctx.new_page()
  q.set_default_timeout(15000)
  errs=[]
  q.on('pageerror',lambda e:errs.append(str(e)))
  q.goto(origin+'/')
  q.locator('.login [type=password]').fill(pw)
  q.locator('.login button').click()
  # 1. Default landing page is #home
  q.wait_for_selector('.home-shell')
  assert q.locator('main h1').inner_text().strip()=='首页'
  assert q.evaluate('document.documentElement.scrollWidth')==1440
  # 2. Switch to Compact preset
  q.get_by_text('紧凑总控台',exact=True).click()
  q.wait_for_selector('.home-shell.dense')
  # 3. Create custom view via prompt, save, and delete
  q.once('dialog',lambda d:d.accept('测试值班台'))
  q.get_by_text('新建视图',exact=True).click()
  q.wait_for_selector('.view-editor')
  q.get_by_text('保存视图',exact=True).click()
  q.wait_for_timeout(300)
  # 4. Global quick search jump to MCP page and back to Home
  q.get_by_placeholder('快速跳转（/ 或 Ctrl+K）').fill('MCP')
  q.locator('.search-item').first.click()
  q.wait_for_timeout(200)
  assert q.evaluate('location.hash')=='#mcp'
  q.locator('nav a').first.click()
  q.wait_for_selector('.home-shell')
  # 5. Multi-URL failover shortcut test: priority #1 dead port -> priority #2 reachable origin
  sc_test=[dict(id='failover-test',name='故障转移测试',group='测试',note='优先1失败转2',timeout=600,links=[
   dict(url='http://127.0.0.1:19999',label='不可达端口',scope='auto'),
   dict(url=origin+'/',label='可达私网',scope='auto')
  ])]
  r=requests.post(base+'home',json=dict(op='save_shortcuts',value=sc_test),headers=h,timeout=12)
  assert r.status_code==200
  q.reload()
  q.wait_for_selector('.home-shell')
  with ctx.expect_page() as new_page_info:
   q.get_by_text('故障转移测试',exact=True).click()
  popup=new_page_info.value
  popup.wait_for_url(origin+'/**',timeout=10000)
  assert popup.url.startswith(origin+'/')
  popup.close()
  # 6. Prefs page: switch theme (dark/light/system) and default_page -> #dashboard
  q.goto(origin+'/#prefs')
  q.wait_for_selector('.prefs-wrap')
  q.get_by_text('深色',exact=True).last.click()
  assert q.evaluate('document.documentElement.dataset.theme')=='dark'
  q.get_by_text('浅色',exact=True).last.click()
  assert not q.evaluate('document.documentElement.dataset.theme')
  q.get_by_text('跟随系统',exact=True).click()
  q.locator('.prefs-wrap select').first.select_option('#dashboard')
  q.get_by_text('保存设置',exact=True).click()
  q.get_by_text('偏好设置已保存并同步',exact=True).wait_for()
  q.goto(origin+'/')
  q.locator('main h1',has_text='自定义看板').wait_for(timeout=10000)
  # Verify mobile 375px layout on Home & Prefs
  q.goto(origin+'/#prefs')
  q.wait_for_selector('.prefs-wrap')
  q.set_viewport_size(dict(width=375,height=900))
  q.wait_for_timeout(200)
  assert q.evaluate('document.documentElement.scrollWidth')==375
  q.goto(origin+'/#home')
  q.wait_for_selector('.home-shell')
  assert q.evaluate('document.documentElement.scrollWidth')==375
  assert not errs,errs
  b.close()
 print('PASS smoke_home: default #home, presets, custom view, search jump, multi-URL failover, prefs theme/default_page, 1440/375 UI')
finally:
 requests.post(base+'prefs',json=dict(op='save',value=orig_prefs),headers=h,timeout=12)
 # Restore original prefs (clean up test view & test shortcut)
 if orig_views is None:
  subprocess.run(['ssh',smoke.ssh(),smoke.render('python3 -c "import sqlite3;c=sqlite3.connect(\'/var/lib/observe-v2/platform.db\');c.execute(\'delete from prefs where k=?\',(\'home_views\',));c.commit()"')],check=True)
 else:
  requests.post(base+'home',json=dict(op='save_views',value=orig_views),headers=h,timeout=12)
 if orig_shortcuts is None:
  subprocess.run(['ssh',smoke.ssh(),smoke.render('python3 -c "import sqlite3;c=sqlite3.connect(\'/var/lib/observe-v2/platform.db\');c.execute(\'delete from prefs where k=?\',(\'home_shortcuts\',));c.commit()"')],check=True)
 else:
  requests.post(base+'home',json=dict(op='save_shortcuts',value=orig_shortcuts),headers=h,timeout=12)
 requests.post(base+'action',json=dict(op='logout'),headers=h,timeout=12)
