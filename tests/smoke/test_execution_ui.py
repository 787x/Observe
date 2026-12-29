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
 q.goto(smoke.private()+'/#execution')
 q.locator('.login [type=password]').fill(pw);q.locator('.login button').click()
 q.wait_for_selector('.platform')
 q.on('pageerror',lambda e:print(str(e)[:150]))
 q.wait_for_selector('.targets .target')
 assert q.locator('.targets .target').count()==5
 for w in [375,1440]:
  q.set_viewport_size(dict(width=w,height=950))
  print('width',q.evaluate('document.documentElement.scrollWidth'))
  assert q.evaluate('document.documentElement.scrollWidth')==w
  q.get_by_text('结果与日志',exact=True).first.click()
  q.get_by_text('执行日志',exact=True).wait_for()
  q.keyboard.press('Escape')
 q.locator('.targets .target').first.click()
 q.get_by_text('执行只读检查',exact=False).first.click()
 q.get_by_text('已提交任务',exact=False).first.wait_for()
 q.wait_for_timeout(5000)
 q.get_by_text('结果与日志',exact=True).first.click()
 q.get_by_text('CPU 核心',exact=True).first.wait_for()
 q.keyboard.press('Escape')
 print('UI submit, refresh and details PASS')
 q.locator('header button').last.click()
 q.wait_for_selector('.login')
 b.close()
