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
 for w in [375,1440]:
  q.set_viewport_size(dict(width=w,height=900))
  q.wait_for_selector('.tile')
  print('width',q.evaluate('document.documentElement.scrollWidth'),q.locator('.bars i').count())
  for sel in ['.tile','.bars','.strip:has(progress)']:
   q.locator(sel).first.click()
   q.wait_for_selector('.insight[open]')
   print(sel,q.locator('.insight[open] svg').count())
   if sel=='.bars':
    for period in ['1 小时','6 小时','24 小时','7 天']:
     q.get_by_text(period,exact=True).click()
     assert q.locator('.insight[open] .detail i').count()==60
    q.locator('.insight[open]').screenshot(path='network'+str(w)+'.png')
   q.keyboard.press('Escape')
  for i in [4,5]:
   q.locator('.platform .grid article').nth(i).locator('[role=button]').first.click()
   q.wait_for_selector('.insight[open]')
   q.keyboard.press('Escape')
  q.locator('.platform .grid').screenshot(path='panel'+str(w)+'.png')
 q.goto(smoke.private()+'/#api')
 q.get_by_text('新增接口',exact=True).click()
 q.wait_for_selector('.editor')
 q.goto(smoke.private()+'/#business')
 q.get_by_text('新增记录',exact=True).click()
 q.get_by_text('取消',exact=True).first.click()
 q.get_by_text('文件存储',exact=True).click()
 q.wait_for_selector('text=存储目标')
 q.locator('header button').last.click()
 q.wait_for_selector('.login')
 b.close()
