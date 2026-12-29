import json,subprocess as sp,threading,uuid,re,os,base64,ipaddress
from pathlib import Path
import schedule
lock=threading.RLock()
devices={}
def init(db,hosts,names):
 global connect
 connect=db
 with db() as c:
  c.execute('create table if not exists devices(id text primary key, value text)')
  for k,t in hosts.items():
   u,_,ip=t.partition('@')
   d=dict(id=k,name=names[k],user=u,host=ip,port=22,group='远端' if ip else '本机',interval=60,enabled=True,limits={},schedule=schedule.default_schedule(),archived=False,legacy=True)
   c.execute('insert or ignore into devices values(?,?)',(k,json.dumps(d)))
  for k,v in c.execute('select * from devices'):
   item=json.loads(v)
   item['schedule']=schedule.normalize_schedule(item)
   devices[k]=item
def save(d):
 with connect() as c:c.execute('insert or replace into devices values(?,?)',(d['id'],json.dumps(d)))
 devices[d['id']]=d
def target(d):return d['user']+'@'+d['host'] if d['host'] else ''
def cmd(d,test=False):
 k=d['id']
 return ['ssh','-F','/dev/null','-nT','-oBatchMode=yes','-oConnectionAttempts=1','-oConnectTimeout=6','-oIdentitiesOnly=yes','-oStrictHostKeyChecking='+('accept-new' if test and not d.get('legacy') else 'yes'),'-oUserKnownHostsFile='+('known_hosts' if d.get('legacy') else k+'.hosts'),'-oGlobalKnownHostsFile=/dev/null','-i',k,'-p',str(d['port']),'-l',d['user'],'--',d['host'],'sh -s']
def install(k):
 pub=' '.join(Path(k+'.pub').read_text().split()[:2])
 probe=Path(__file__).with_name('node.sh').read_text()
 return """#!/bin/sh
set -eu
umask 077
dir="$HOME/.ssh"
if [ -d /etc/dropbear ] && [ "$(id -u)" = 0 ]; then dir=/etc/dropbear; fi
mkdir -p "$dir"
script="$dir/observe-KEYID"
cat > "$script" <<'END_OBSERVE_SCRIPT'
PROBE
END_OBSERVE_SCRIPT
chmod 700 "$script"
file="$dir/authorized_keys"
touch "$file"
if ! grep -qF 'PUBKEY' "$file"; then
 printf '\\n%s\\n' "no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty,command=\\"$script\\" PUBKEY observe-KEYID" >> "$file"
fi
echo "Installed $script"
""".replace('KEYID',k).replace('PUBKEY',pub).replace('PROBE',probe)
def change(x,reader):
 with lock:
  op=x['op'];k=x.get('id','')
  d=devices.get(k,{}).copy()
  if op=='save':
   if not d:
    if k:raise ValueError('设备不存在')
    k='dev'+uuid.uuid4().hex[:16];d=dict(id=k,enabled=False,archived=False,schedule=schedule.default_schedule())
   for field in ('name','group'):
    v=x[field].strip()
    if not re.fullmatch(r'[\w .()（）·-]{1,48}',v):raise ValueError('名称和分组请使用文字、数字、空格或短横线')
    d[field]=v
   d['interval']=int(x['interval'])
   if not 30<=d['interval']<=86400:raise ValueError('间隔为 30 至 86400 秒')
   d['limits']={}
   for key,v in x['limits'].items():
    if key not in ('busy','ram','hot','disk','drive','loss','latency','quota','high_checks','offline_checks'):raise ValueError()
    if v=='' :continue
    val=int(v) if key.endswith('checks') else float(v)
    if not 0<val<=(100 if key in ('busy','ram','disk','loss') else 100000):raise ValueError('阈值超出范围')
    d['limits'][key]=val
   if 'schedule' in x:d['schedule']=schedule.validate_schedule(x['schedule'])
   else:d['schedule']=schedule.normalize_schedule(d)
   if k!='ecs':
    h=x['host'].strip();u=x['user'].strip();p=int(x['port'])
    if not re.fullmatch(r'[a-zA-Z0-9_][\w.-]{0,62}',u) or not 1<=p<=65535:raise ValueError('检查用户名与端口')
    try:
     addr=ipaddress.ip_address(h)
     if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:raise RuntimeError()
    except ValueError:
     if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]{0,251}',h):raise ValueError('检查主机地址')
    if (d.get('host'),d.get('user'),d.get('port'))!=(h,u,p):
     d.update(host=h,user=u,port=p,enabled=False,verified=False)
    if k not in devices:sp.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',k],check=True)
  elif not d:raise ValueError('设备不存在')
  elif op=='install' and not d.get('legacy'):return dict(script=install(k))
  elif op=='test':
   _,sample=reader(k,True)
   if not sample['ok']:raise ValueError('连接或采集失败，请检查地址、端口、主机密钥及脚本授权')
   d['verified']=True
   known='known_hosts' if d.get('legacy') else k+'.hosts'
   fingerprint=''
   if k!='ecs':
    host=d['host'] if d['port']==22 else '[%s]:%s'%(d['host'],d['port'])
    keys=sp.check_output(['ssh-keygen','-F',host,'-f',known])
    fingerprint=sp.check_output(['ssh-keygen','-lf','-'],input=keys).decode().strip()
   save(d);return dict(result=sample['kind']+' · '+sample['host'][0]+' · '+str(sample['ms'])+' ms',fingerprint=fingerprint)
  elif op=='pause':d['enabled']=False
  elif op=='resume':
   if not d.get('verified',d.get('legacy')):raise ValueError('先完成连接测试')
   d.update(enabled=True,archived=False)
  elif op=='archive' and k!='ecs':d.update(archived=True,enabled=False)
  elif op=='restore':d.update(archived=False,enabled=False)
  elif op=='purge' and d.get('archived') and not d.get('legacy'):
   with connect() as c:
    for table in ('samples','state','events','traffic'):c.execute('delete from '+table+' where k=?',(k,))
    c.execute('delete from devices where id=?',(k,))
   del devices[k]
   for suffix in ('','.pub','.hosts'):Path(k+suffix).unlink(missing_ok=True)
   return dict(ok=True)
  else:raise ValueError('不支持此操作')
  save(d);return dict(id=k,enabled=d['enabled'])
