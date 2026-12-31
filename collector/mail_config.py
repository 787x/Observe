"""Mail settings without starting a collector or opening its database."""
import json, os, ssl, smtplib, tempfile
from email.message import EmailMessage
from pathlib import Path
root=Path(__file__).resolve().parent

def config():
 path=Path('settings.json')
 cfg=json.loads((path if path.exists() else root/'settings.example.json').read_text(encoding='utf8'))
 cfg.setdefault('daily',False);cfg.setdefault('hour',8)
 cfg.setdefault('nas',{}).setdefault('smart_baseline',{})
 for key,val in dict(loss=20,latency=150,drive=50,quota=16,cert_days=14).items():cfg['limits'].setdefault(key,val)
 return cfg
def send(cfg,title,body):
 m=cfg['smtp']
 msg=EmailMessage()
 msg['From']=m['sender'];msg['To']=', '.join(m['recipients']);msg['Subject']=title
 msg.set_content(body)
 ctx=ssl.create_default_context()
 args=(m['host'],int(m['port']))
 if m['security']=='ssl': client=smtplib.SMTP_SSL(*args,timeout=10,context=ctx)
 elif m['security']=='starttls':
  client=smtplib.SMTP(*args,timeout=10);client.starttls(context=ctx)
 else: raise ValueError('TLS required')
 with client:
  if m['username']:client.login(m['username'],m['password'])
  if client.send_message(msg):raise RuntimeError('recipient rejected')

def save_settings(cfg):
 tmp=tempfile.NamedTemporaryFile('w',encoding='utf8',dir='.',delete=False)
 try:
  with tmp:json.dump(cfg,tmp,ensure_ascii=False,indent=2)
  os.replace(tmp.name,'settings.json')
 finally:
  Path(tmp.name).unlink(missing_ok=True)

