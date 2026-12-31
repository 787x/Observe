import os
import sys
import smoke_config as smoke
from playwright.sync_api import sync_playwright
import uuid
pw=smoke.password()
channel=os.environ.get('OBSERVE_SMOKE_BROWSER_CHANNEL','msedge' if sys.platform=='win32' else '')
page_errors=[]
with sync_playwright() as p:
 b=p.chromium.launch(**({'channel':channel} if channel else {}))
 q=b.new_page(viewport={'width':375,'height':812})
 q.set_default_timeout(5000)
 q.on('pageerror',lambda e:page_errors.append(str(e)))
 q.goto(smoke.private()+'/')
 q.locator('.login [type=password]').fill(pw)
 q.locator('.login button').click()
 q.wait_for_selector('nav a[href="#home"]')
 q.goto(smoke.private()+'/#home')
 search=q.locator('input[placeholder*="快速跳转"]')
 search.focus()
 search.blur()
 q.wait_for_timeout(200)
 q.locator('nav a[href="#overview"]').click()
 q.wait_for_selector('.device')
 print('devices',q.locator('.device').count(),'width',q.evaluate('document.documentElement.scrollWidth'))
 assert q.evaluate("!sessionStorage.sid && !localStorage.trusted")
 before=q.locator('html').get_attribute('data-theme')
 q.locator('#themeBtn').click()
 assert q.locator('html').get_attribute('data-theme')!=before
 for route in ('#home','#dashboard','#services','#api','#business','#notifications','#execution','#workflows','#mcp','#security','#prefs'):
  q.goto(smoke.private()+'/'+route)
  q.wait_for_selector('.platform')
  q.wait_for_timeout(150)
 if os.getenv('OBSERVE_SMOKE_PROFILE_SWITCH')=='1':
  q.goto(smoke.private()+'/#security')
  switch=q.get_by_role('switch',name='个人模式')
  switch.wait_for()
  assert switch.is_enabled() and switch.get_attribute('aria-checked')=='false'
  q.once('dialog',lambda dialog:dialog.accept())
  switch.click()
  q.locator('#reauth input[type=password]').fill(pw)
  q.locator('#reauth button[type=submit]').click()
  q.wait_for_selector('[role=switch][aria-checked=true]')
  q.reload()
  q.wait_for_selector('[role=switch][aria-checked=true]')
  q.once('dialog',lambda dialog:dialog.accept())
  q.get_by_role('button',name='跟随部署配置').click()
  q.wait_for_selector('[role=switch][aria-checked=false]')
 q.locator('nav a[href="#projects"]').click()
 q.wait_for_selector('.platform select')
 statuses=q.evaluate("""async name=>{
 const post=async(op,id)=>{let r=await fetch('/api/action',{method:'POST',headers:{'X-Observe-Browser':'1','Content-Type':'application/json'},body:JSON.stringify({op,id,name,status:true})});if(!r.ok)throw Error(op);return r.json()}
 const read=()=>fetch('/api/dashboard',{headers:{'X-Observe-Browser':'1'}}).then(r=>r.json())
 await post('project');let id=(await read()).projects.find(x=>x.name===name).id
 await post('client',id);let i=(await read()).clients.find(x=>x.p===id).id
 let t=(await post('issue',i)).secret
 let req=async p=>(await fetch('/api/v1/status?project='+p,{headers:{Authorization:'Bearer '+t}})).status
 let result=[await req(id),await req(1)];await post('revoke',i);result.push(await req(id))
 await post('remove',i);await post('drop',id);await post('logout');result.push((await fetch('/api/dashboard',{headers:{'X-Observe-Browser':'1'}})).status);return result
 }""",'test-'+uuid.uuid4().hex[:8])
 assert statuses==[200,403,401,401],statuses
 assert not page_errors, f'Unhandled browser page errors: {page_errors}'
 print('routes, project access, isolation, revoke, logout PASS')
 b.close()


