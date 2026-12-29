import smoke_config as smoke
from playwright.sync_api import sync_playwright
import subprocess
pw=smoke.password()
with sync_playwright() as p:
 b=p.chromium.launch(channel='msedge')
 q=b.new_page(viewport={'width':375,'height':812})
 q.set_default_timeout(7000)
 q.goto(smoke.public()+'/')
 q.wait_for_selector('.login button')
 print('TLS login',q.evaluate("async()=> (await fetch('/api/monitor/data')).status"))
 q.goto(smoke.private()+'/#dashboard')
 q.locator('.login [type=password]').fill(pw);q.locator('.login button').click()
 q.wait_for_selector('.platform')
 q.on('pageerror',lambda e:print(str(e)[:150]))
 q.wait_for_selector('.tile')
 with q.expect_response(lambda r:r.url.endswith('/api/dashboard'),timeout=41000) as r:
  q.wait_for_timeout(31500)
 print('refresh',r.value.status)
 q.locator('header button').last.click()
 q.wait_for_selector('.login')
 b.close()
