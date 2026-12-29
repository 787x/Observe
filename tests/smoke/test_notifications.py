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
 q.goto(smoke.private()+'/#notifications')
 q.locator('.login [type=password]').fill(pw);q.locator('.login button').click()
 q.wait_for_selector('.platform')
 q.on('pageerror',lambda e:print(str(e)[:150]))
 import uuid
 repo='observe-test/'+uuid.uuid4().hex[:12]
 q.get_by_text('两地 HTTPS 心跳').wait_for()
 assert q.locator('.platform .line .good').count()>=2
 q.get_by_placeholder('所有者/仓库名').fill(repo)
 q.get_by_text('创建订阅',exact=True).click()
 q.get_by_text('已保存，隐藏密钥').wait_for()
 assert q.evaluate('document.documentElement.scrollWidth')<=375
 q.get_by_text('已保存，隐藏密钥').click()
 box=q.locator('div.line').filter(has_text=repo)
 box.get_by_text('启用',exact=True).click()
 box.get_by_text('保存设置').click()
 box.get_by_text('已暂停',exact=True).wait_for()
 q.on('dialog',lambda d:d.accept())
 box.get_by_text('移除空订阅').click()
 box.wait_for(state='detached')
 print('mobile subscription create, pause and remove PASS')
 q.locator('header button').last.click()
 q.wait_for_selector('.login')
 b.close()
