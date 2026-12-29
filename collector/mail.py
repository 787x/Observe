"""Run on ECS as observe, from /var/lib/observe."""
import getpass,json,os
from pathlib import Path
from observe import send, config
path=Path('settings.json')
cfg=config()
m=cfg['smtp']
def save():
 tmp=path.with_suffix('.new')
 tmp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
 tmp.chmod(0o600);os.replace(tmp,path)
choice=input('1 配置并发送测试邮件 / 2 关闭邮件 / 回车退出: ').strip()
if choice not in ('1','2'):quit()
if choice=='2':
 m['enabled']=False;save();print('已关闭');quit()
def ask(key,title):
 return input(f'{title} [{m[key]}]: ').strip() or m[key]
m['host']=ask('host','SMTP 主机')
if not m['host']:quit()
m['security']=ask('security','加密 ssl 或 starttls')
m['port']=int(ask('port','端口'))
m['username']=ask('username','用户名')
m['password']=getpass.getpass('SMTP 授权码（留空保留）: ') or m['password']
m['sender']=ask('sender','发件地址')
v=input('收件地址（多个用英文逗号分隔，留空保留）: ').strip()
if v:m['recipients']=[a.strip() for a in v.split(',') if a.strip()]
if not m['sender'] or not m['recipients']:quit('需要发件与收件地址')
print('收件人',m['recipients'])
if input('发送测试邮件并在成功后启用？[y/N] ').lower()=='y':
 try:send(cfg,'监控中心 · 测试邮件','邮件通知测试成功')
 except Exception as e:quit('失败，未保存 '+type(e).__name__)
 m['enabled']=True;save();print('已启用，下一轮采集生效')
