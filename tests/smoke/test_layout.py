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
 q.get_by_text('自定义布局',exact=True).click()
 q.locator('.platform button').filter(has_text='保存').first.click()
 q.wait_for_timeout(650);q.reload();q.wait_for_selector('.platform')
 print('layout',q.locator('.platform .grid article').count())
 q.locator('header button').last.click()
 q.wait_for_selector('.login')
 print('logout OK')
 b.close()
