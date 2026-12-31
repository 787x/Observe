import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import observe_config as cfg_env
import concurrent.futures as cf,subprocess as sp,time,json,sqlite3,os,ssl,smtplib,sys,hmac,base64,threading
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
if cfg_env.env.get('OBSERVE_DATA_DIR'):
 path=Path(cfg_env.env['OBSERVE_DATA_DIR'])
 path.mkdir(parents=True,exist_ok=True)
 os.chdir(path)
root=Path(__file__).resolve().parent
hosts={'ecs':'',**cfg_env.SSH}
names={k:'本机' if k=='ecs' else k for k in hosts}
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
if '--test-mail' in sys.argv:
 send(config(),'监控中心 · 测试邮件','SMTP 已连接');sys.exit()
def db():
 return sqlite3.connect('metrics.db',timeout=10)
def _init_queue(c):
 # An explicit integer primary key survives VACUUM. Never reuse a sent
 # message's ID while the corresponding incident may still be active.
 c.execute('begin immediate')
 cols=list(c.execute('pragma table_info(queue)'))
 if cols and not any(col[1]=='mail_id' and col[5] for col in cols):
  c.execute('alter table queue rename to queue_legacy')
  c.execute('create table queue(mail_id integer primary key autoincrement,t integer,title text,body text)')
  c.execute('insert into queue(mail_id,t,title,body) select rowid,t,title,body from queue_legacy order by rowid')
  c.execute('drop table queue_legacy')
  # Old implicit row IDs may already have shifted. Reconcile from events.
  c.execute('drop table if exists queued_alerts')
 elif not cols:
  c.execute('create table queue(mail_id integer primary key autoincrement,t integer,title text,body text)')
with db() as c:
 c.executescript("""CREATE TABLE IF NOT EXISTS traffic(day text,k text,rx integer,tx integer,first integer,primary key(day,k));
 CREATE TABLE IF NOT EXISTS reports(day text primary key);
 CREATE TABLE IF NOT EXISTS samples(t integer,k text,data text,primary key(t,k));
 CREATE TABLE IF NOT EXISTS events(t integer,k text,msg text);
 CREATE INDEX IF NOT EXISTS bytime on events(t);
 CREATE TABLE IF NOT EXISTS state(k text primary key,data text);
 CREATE TABLE IF NOT EXISTS heartbeats(k text primary key,t integer,ip text,info text);
 CREATE TABLE IF NOT EXISTS mac_names(mac text primary key,name text,updated integer);""")
 _init_queue(c)
state={k:json.loads(v) for k,v in c.execute('select * from state')}
from datetime import date,timedelta
import re,ddns
with db() as c:c.execute('create index if not exists byhost on samples(k,t)')
import fleet,schedule
fleet.init(db,hosts,names)
devices=fleet.devices
def read(k,test=False):
 item=devices[k]
 start=time.monotonic()
 d={'ok':False,'t':int(time.time())}
 try:
  cmd=fleet.cmd(item,test) if item['host'] else ['sh',str(root/'probe.sh')]
  out=sp.check_output(cmd,timeout=24,text=True)
  require_valid(out.strip().endswith('done'))
  d['ms']=round(1000*(time.monotonic()-start))
  d.update(wifi=[],smart=[],pool=[],btrfs=[],links={},disk={},proc=[],raid=[],container=[],temps=[])
  for line in out.splitlines():
   if not line.strip():continue
   a,*b=line.split()
   if a in ('smart','pool','btrfs'):d[a].append(json.loads(line.split(' ',1)[1]))
   if a=='kind':d['kind']=' '.join(b)
   if a=='wifi' and len(b)>=7:d[a].append(line.split(maxsplit=8)[1:])
   if a=="global6":d.setdefault("global6",[]).append(b[0])
   if a=='link' and len(b)==4:d['links'][b[0]]=[int(b[1]),int(b[2]),float(b[3])]
   if a=='temp' and b and 0<int(b[0])<150000:d['temps'].append(int(b[0])/1000)
   if a=='disk':d['disk'][b[0]]=[int(b[1]),int(b[2]),int(b[3][:-1])]
   if a in ('proc','raid','container'):d[a].append(' '.join(b))
   if a in ('net','mem','uptime','cpu','load','host','cores','nat','leases'):d[a]=b
  t,av,sw,sf=map(int,d['mem']);d['ram']=round(100*(1-av/t),1)
  d['hot']=max(d['temps'],default=None)
  d['used']=max(v[2] for v in d['disk'].values())
  prev=state.get(k,{}).get('prev',{})
  for disk in d['smart']:
   if disk.get('sleep'):
    old=next((i for i in prev.get('smart',[]) if i['dev']==disk['dev']),{})
    if old.get('seen'):disk.update(old,sleep=True,temp=None)
   elif disk.get('model'):disk['seen']=d['t']
  if prev and int(d['uptime'][0])>int(prev['uptime'][0]):
   delta=int(d['cpu'][0])-int(prev['cpu'][0])
   if delta>0:d['busy']=round(max(0,min(100,100*(1-(int(d['cpu'][1])-int(prev['cpu'][1]))/delta))),1)
   if len(d.get('net',[]))==len(prev.get('net',[]))==3 and d['net'][0]==prev['net'][0]:
    if prev['net'][0]==d['net'][0]:d['delta']=[max(0,int(d['net'][i])-int(prev['net'][i])) for i in (1,2)]
    for i,m in [(1,'rx'),(2,'tx')]:d[m]=round(max(0,int(d['net'][i])-int(prev['net'][i]))/max(1,d['t']-prev['t']),1)
  d.setdefault('kind','OpenWrt' if 'leases' in d else '存储服务器' if d['pool'] or d['raid'] else 'Linux')
  if not d.get('host') or len(d['host'])<3:raise ValueError()
  d['links']={key:v for key,v in d.get('links',{}).items() if key in cfg_env.LINKS and cfg_env.LINKS[key][0]==k}
  d['ok']=True
 except Exception as e:d['error']=type(e).__name__;print(k,e,flush=True)
 return k,d
OFFLINE_KEYS={'采集失败','Tailscale 或子网转发异常（公网心跳正常）','疑似断网、停电或路由器离线（公网心跳超时）'}
def _close_without_recovery(c,k,key,ts,action='静默'):
 pending=state[k].get('alert_mail',{})
 if key in pending:
  c.execute('delete from queue where mail_id=?',(pending.pop(key),))
 else:
  # Pre-upgrade incidents lack IDs. Only cancel an unambiguous match
  # for the latest opening event, including when the device was renamed.
  suffix=' · '+key
  event=c.execute("""select t,msg from events where k=? and msg like '告警 · %'
   and substr(msg,-length(?))=? order by t desc,rowid desc limit 1""",(k,suffix,suffix)).fetchone()
  if event and c.execute('select count(*) from events where t=? and msg=?',event).fetchone()[0]==1:
   c.execute('delete from queue where t=? and title=?',event)
 c.execute('insert into events values(?,?,?)',(int(ts),k,action+' · '+devices[k]['name']+' · '+key))

def _reconcile_checks(c,now_ts):
 # Check configuration is loaded once at startup. Missing probe results
 # are not a configuration change and must never clear a live alert.
 for k,st in state.items():
  if k not in devices:continue
  records=ddns.records.get(k,{})
  link_names={name for owner,name in cfg_env.LINKS.values() if owner==k}
  changed=False
  for key in set(st['counts'])|set(st['active']):
   if key.startswith(('证书异常 ','证书即将到期 ')):
    domain=key.split(' ',1)[1]
    if domain in records and records[domain][1]=='https':continue
   elif key.startswith(('DDNS ','Web 不可达 ')):
    domain=key.removeprefix('DDNS ').removeprefix('Web 不可达 ').split(' ',1)[0]
    if domain in records:continue
   elif key.endswith((' 丢包',' 延迟过高')):
    if key.rsplit(' ',1)[0] in link_names:continue
   else:continue
   st['counts'].pop(key,None)
   if key in st['active']:
    st['active'].remove(key)
    _close_without_recovery(c,k,key,now_ts,'停止监控')
   changed=True
  if changed:c.execute('insert or replace into state values(?,?)',(k,json.dumps(st)))

with db() as c:_reconcile_checks(c,time.time())

def _incident_key(st,reason,matches):
 # A changing diagnosis must not split a continuous failure. Keep the
 # original active title, but use the latest reason until the threshold.
 for key in st['active']:
  if matches(key):return key
 for key in list(st['counts']):
  if key!=reason and matches(key):
   st['counts'][reason]=st['counts'].get(reason,0)+st['counts'].pop(key)
 return reason

def _suppressed_key(key,win):
 if not win['active_off']:return False
 sup=win['suppress']
 if key in OFFLINE_KEYS:return sup['offline']
 if key=='公网心跳超时（Tailscale 正常）':return sup['heartbeat']
 if key.startswith('DDNS ') or key.startswith('Web 不可达 '):return sup['ddns']
 if key.endswith(' 丢包') or key.endswith(' 延迟过高'):return sup['links']
 return False
def _apply_window_silence(c,k,win,now_ts):
 if not win['active_off']:return
 st=state.get(k)
 if not st:return
 changed=False
 for key in list(st.get('counts',{})):
  if _suppressed_key(key,win) and key not in st.get('active',[]):
   st['counts'].pop(key,None);changed=True
 if win['clear_active_on_window']:
  for key in list(st.get('active',[])):
   if _suppressed_key(key,win):
    st['active'].remove(key);st['counts'].pop(key,None);changed=True
    _close_without_recovery(c,k,key,now_ts)
 if changed:c.execute('insert or replace into state values(?,?)',(k,json.dumps(st)))
def evaluate(c,k,d,cfg,win=None):
 opts=devices[k]['limits']
 cfg={**cfg,k:{**cfg.get(k,{}),**opts},'limits':{**cfg['limits'],**opts},**opts}
 if win is None:win=schedule.evaluate_window(devices[k],d['t'])
 sup=win['suppress']
 suppress_offline=win['active_off'] and sup['offline']
 suppress_hb=win['active_off'] and sup['heartbeat']
 suppress_ddns=win['active_off'] and sup['ddns']
 suppress_links=win['active_off'] and sup['links']
 st=state.setdefault(k,{'counts':{},'active':[]})
 # Keep the latest failed attempt visible without counting it in reports.
 if suppress_offline and not d['ok']:
  st['silent_failure']=d['t']
  st['silent_dns']=d.get('dns')
 else:
  st.pop('silent_failure',None)
  st.pop('silent_dns',None)
 bad={}
 # Muted checks can recover existing alerts only with positive evidence.
 healthy=set()
 healthy_domains=[]
 hb_row=c.execute('select t,ip from heartbeats where k=?',(k,)).fetchone()
 hb_limit=max(180,cfg['offline_checks']*60+30)
 hb_stale=bool(hb_row and (d['t']-hb_row[0])>hb_limit)
 if hb_row:d['hb']={'t':hb_row[0],'ip':hb_row[1]}
 # HTTPS is probed independently of SSH. Unknown results cannot confirm recovery.
 lim=cfg['limits']
 for item in d.get('dns',[]):
  invalid='证书异常 '+item['domain']
  expiring='证书即将到期 '+item['domain']
  if item.get('cert_ok') is False:
   bad[invalid]=1
   continue
  if item.get('cert_ok') is True:healthy.add(invalid)
  if item.get('cert_days') is not None:
   if item['cert_days']<lim['cert_days']:bad[expiring]=1
   else:healthy.add(expiring)
 if not d['ok']:
  if not suppress_offline:
   if not hb_row:reason='采集失败'
   elif hb_stale:reason='疑似断网、停电或路由器离线（公网心跳超时）'
   else:reason='Tailscale 或子网转发异常（公网心跳正常）'
   bad[_incident_key(st,reason,OFFLINE_KEYS.__contains__)]=cfg['offline_checks']
 else:
  st['prev']=d
  if hb_row and not hb_stale:healthy.add('公网心跳超时（Tailscale 正常）')
  if hb_row and hb_stale and not suppress_hb:bad['公网心跳超时（Tailscale 正常）']=cfg['offline_checks']
  for item in d.get('dns',[]):
   if item.get('error')=='':healthy_domains.append('DDNS '+item['domain']+' ')
   if item.get('web_err')=='' and item.get('cert_ok') is not False:healthy_domains.append('Web 不可达 '+item['domain']+' ')
   if not suppress_ddns:
    for field,label in (('error','DDNS '),('web_err','Web 不可达 ')):
     if item.get(field):
      prefix=label+item['domain']+' '
      bad[_incident_key(st,prefix+item[field],lambda key:key.startswith(prefix))]=cfg['offline_checks']
  day=date.today().isoformat()
  c.execute('insert into traffic values(?,?,?,?,?) on conflict(day,k) do update set rx=rx+excluded.rx,tx=tx+excluded.tx',(day,k,*d.get('delta',[0,0]),d['t']))
  if k=='ecs' and c.execute('select sum(tx) from traffic where day like ? and k=?',(day[:7]+'%',k)).fetchone()[0]>=lim['quota']*10**9:bad['月发送量超限']=1
  base=cfg.get('nas',{}).get('smart_baseline',{})
  for h in d.get('smart',[]):
   b=base.get(h['dev'],{})
   a=h.get('attrs',{})
   if h.get('passed') is False or any(a.get(j,0)>b.get(j,0) for j in ('5','197','198')):bad[h['dev']+' SMART 异常']=1
   elif any(a.get(j,0)>0 for j in ('5','197','198')) or h.get('failing'):h['baseline_warn']=True
   if (h.get('temp') or 0)>=lim['drive']:bad[h['dev']+' 盘温过高']=cfg['high_checks']
  for bt in d.get('btrfs',[]):
   b_read=base.get(bt.get('mount'),{}).get('read_io',0)
   if bt.get('read',0)>b_read or bt.get('write',0)>0 or bt.get('corrupt',0)>0:bad['Btrfs '+bt['mount']+' I/O 错误']=1
  for pool in d.get('pool',[]):
   if pool['status']!='ONLINE' or any(int(x)>0 for x in pool['counts'] if x.isdigit()) or 'No known data errors' not in pool['errors']:bad['ZFS 存储池异常']=1
  for link,(n,r,ms) in d.get('links',{}).items():
   loss_key=labels[link]+' 丢包'
   latency_key=labels[link]+' 延迟过高'
   if n and 100*(n-r)/n>=lim['loss']:
    if not suppress_links:bad[loss_key]=cfg['high_checks']
   elif n:healthy.add(loss_key)
   if ms>=lim['latency']:
    if not suppress_links:bad[latency_key]=cfg['high_checks']
   elif r:healthy.add(latency_key)
  for key,label in [('busy','CPU'),('ram','内存'),('hot','温度')]:
   if (d.get(key) or 0)>=cfg[k].get(key,cfg['limits'][key]):bad[label+'过高']=cfg['high_checks']
  for path,v in d['disk'].items():
   if v[2]>=cfg[k].get('disk',cfg['limits']['disk']):bad[path+' 空间不足']=cfg['high_checks']
  for r in d['raid']:
   if '_' in r:bad[r.split()[0]+' 阵列降级']=1
  for name in cfg[k].get('containers',[]):
   if not any(x.startswith(name+' Up ') and '(unhealthy)' not in x for x in d['container']):bad[name+' 容器异常']=2
 for key in set(st['counts'])|set(st['active'])|set(bad):
  if key.startswith(('证书异常 ','证书即将到期 ')):
   if key not in bad and key not in healthy:continue
  elif not d['ok'] and key not in OFFLINE_KEYS:continue
  active=key in st['active']
  if key in bad:
   st['counts'][key]=st['counts'].get(key,0)+1
   if active or st['counts'][key]<bad[key]:continue
   st['active'].append(key)
  else:
   st['counts'].pop(key,None)
   if not active:continue
   recovered=d['ok'] and (key in OFFLINE_KEYS or key in healthy or key.startswith(tuple(healthy_domains)))
   if _suppressed_key(key,win) and not recovered:
    if not win['clear_active_on_window']:continue
    st['active'].remove(key)
    _close_without_recovery(c,k,key,d['t'])
    continue
   if (key.startswith(('DDNS ','Web 不可达 ')) or key.endswith((' 丢包',' 延迟过高'))) and not recovered:continue
   st['active'].remove(key)
   st.get('alert_mail',{}).pop(key,None)
  title=('恢复 · ' if active else '告警 · ')+devices[k]['name']+' · '+key
  c.execute('insert into events values(?,?,?)',(d['t'],k,title))
  mail_id=None
  if cfg['smtp']['enabled']:
   mail_id=c.execute('insert into queue(t,title,body) values(?,?,?)',(d['t'],title,time.strftime('%F %T')+' 上海时间\n'+title)).lastrowid
  if not active:st.setdefault('alert_mail',{})[key]=mail_id
 c.execute('insert or replace into state values(?,?)',(k,json.dumps(st)))
labels={k:v[1] for k,v in cfg_env.LINKS.items()}
def links(c,start,end):
 result={}
 for key,label in labels.items():
  rows=list(c.execute("select t,json_extract(data,?) from samples where k=? and t>=? and t<? order by t",('$.links.'+key,cfg_env.LINKS[key][0],start,end)))
  points=[[t,*json.loads(v)] for t,v in rows if v]
  n=sum(x[1] for x in points);r=sum(x[2] for x in points)
  result[key]=dict(name=label,count=n,received=r,avg=round(sum(x[2]*x[3] for x in points)/r,1) if r else None,loss=round(100*(n-r)/n,2) if n else None,points=points[-60:])
 return result
def _latest_sample(c,k):
 row=c.execute('select data from samples where k=? order by t desc limit 1',(k,)).fetchone()
 d=json.loads(row[0]) if row else dict(ok=False,t=0)
 st=state.get(k,{})
 failed=st.get('silent_failure')
 if failed is not None and failed>=d['t']:
  d=dict(ok=False,t=failed)
  if st.get('silent_dns') is not None:d['dns']=st['silent_dns']
 if 'dns' in d:
  records=ddns.records.get(k,{})
  d['dns']=[item for item in d['dns'] if item['domain'] in records
            and item.get('proto',records[item['domain']][1])==records[item['domain']][1]]
 return d

def report(c,day):
 start=int(time.mktime(time.strptime(day,'%Y-%m-%d')));end=start+86400
 lines=['设备日报  '+day+'（北京时间）','按实采样本统计，缺测不计作在线。','']
 for k in list(devices):
  if devices[k]['archived']:continue
  total,ok,cpu,ram,temp=c.execute("select count(*),sum(json_extract(data,'$.ok')),avg(json_extract(data,'$.busy')),max(json_extract(data,'$.ram')),max(json_extract(data,'$.hot')) from samples where t>=? and t<? and k=?",(start,end,k)).fetchone()
  rx,tx=c.execute('select rx,tx from traffic where day=? and k=?',(day,k)).fetchone() or (0,0)
  mode=schedule.normalize_schedule(devices[k])['mode']
  mode_note=' · 按计划关机' if mode=='scheduled' else ' · 按需开机' if mode=='on_demand' else ''
  lines.extend([devices[k]['name']+f'  成功 {ok or 0}/{total} 次  按设备采集计划'+mode_note,f'平均 CPU {round(cpu,1) if cpu!=None else "—"}%  最高内存 {ram or "—"}%  最高温度 {temp or "—"}°C',f'接收 {rx/1e9:.3f} GB  发送 {tx/1e9:.3f} GB',''])
 for x in links(c,start,end).values():
  lines.append(x['name']+('  平均 %s ms  丢包 %s%%'%(x['avg'] if x['avg']!=None else '—',x['loss']) if x['count'] else '  无样本'))
 dns_all=[]
 for k in ddns.records:
  dns_all.extend(_latest_sample(c,k).get('dns',[]))
 if dns_all:
  certs=[x for x in dns_all if x.get('proto')=='https']
  ok_c=sum(1 for x in certs if x.get('cert_ok'))
  min_d=min((x['cert_days'] for x in certs if x.get('cert_days') is not None),default=None)
  lines.append(f'域名与证书  DNS {sum(1 for x in dns_all if not x.get("error"))}/{len(dns_all)}  证书 {ok_c}/{len(certs)}  最短剩余 {min_d if min_d is not None else "—"} 天')
 lines+=['','告警与恢复']
 lines.extend([time.strftime('%H:%M',time.localtime(t))+' '+m for t,m in c.execute('select t,msg from events where t>=? and t<? order by t',(start,end))] or ['无记录'])
 return '\n'.join(lines)

def read_with_dns(k):
 k,d=read(k)
 if k in ddns.records:
  try:ddns.collect(k,d)
  except Exception:d['dns']=[dict(domain=sub,label=val[0],proto=val[1],port=val[2],values=[],error='查询失败') for sub,val in ddns.records[k].items()]
 return k,d
def tick(results):
 cfg=config()
 now_ts=time.time()
 with db() as c:
  windows={k:schedule.evaluate_window(item,now_ts) for k,item in list(devices.items()) if item['enabled']}
  for k,current in windows.items():
   _apply_window_silence(c,k,current,now_ts)
  for k,d in results:
   # An in-flight check may overlap either edge of the silence window.
   current=windows[k]
   win=current if current['active_off'] else schedule.evaluate_window(devices[k],d['t'])
   evaluate(c,k,d,cfg,win)
   if d['ok'] or not (win['active_off'] and win['suppress']['offline']):
    c.execute('insert or replace into samples values(?,?,?)',(d['t'],k,json.dumps(d)))
  now=time.localtime()
  if cfg['daily'] and cfg['smtp']['enabled'] and now.tm_hour>=cfg['hour']:
   day=str(date.today()-timedelta(days=1))
   if c.execute('insert or ignore into reports values(?)',(day,)).rowcount:
    c.execute('insert into queue(t,title,body) values(?,?,?)',(int(time.time()),'设备日报 · '+day,report(c,day)))
  c.execute('delete from samples where t<?',(time.time()-86400*cfg['days'],))
  c.execute('delete from events where t<?',(time.time()-90*86400,))
  c.commit()
  if cfg['smtp']['enabled']:
   for row,title,body in c.execute('select mail_id,title,body from queue order by mail_id limit 5').fetchall():
    try:send(cfg,title,body)
    except Exception as e:
     print('SMTP',type(e).__name__,flush=True);break
    c.execute('delete from queue where mail_id=?',(row,));c.commit()
def loop():
 pending={};due={};last=0
 with cf.ThreadPoolExecutor(8) as pool:
  while True:
   try:
    now=time.time();results=[]
    for k,item in list(devices.items()):
     if k in pending:
      f,old=pending[k]
      if not f.done():continue
      del pending[k]
      if old==item and item['enabled']:results.append(f.result())
     if not item['enabled']:due.pop(k,None);continue
     win=schedule.evaluate_window(item,now)
     if win['mode']=='scheduled' and win['in_window']:
      if win['window_action']=='skip':due.pop(k,None);continue
      step=win['probe_interval']
     else:step=item['interval']
     if now>=due.get(k,(0,None,None))[0] or due[k][1]!=item or due[k][2]!=step:
      pending[k]=(pool.submit(read_with_dns,k),item)
      due[k]=(now+step,item,step)
    if results or now-last>=60:
     with fleet.lock:
      tick([(k,d) for k,d in results if k in devices and devices[k]['enabled']])
     last=now
   except Exception as e:print('scheduler',repr(e),flush=True)
   time.sleep(1)
def api():
 with db() as c:
  now=int(time.time())
  data={}
  for k,item in list(devices.items()):
   if item['archived']:continue
   d=_latest_sample(c,k)
   win=schedule.evaluate_window(item,now)
   # Only a sample from this window may use its longer freshness period.
   probing=win['in_window'] and win['window_action']=='probe' and d['t']>=win['window_start']
   eff_interval=win['probe_interval'] if probing else item['interval']
   fresh=bool(item['enabled'] and d.get('ok') and (now-d.get('t',0))<max(150,eff_interval*2+30))
   scheduled_off=bool(item['enabled'] and not fresh and win['active_off'] and win['suppress']['offline'])
   power_state='paused' if not item['enabled'] else 'online' if fresh else ('scheduled_off' if scheduled_off and win['mode']=='scheduled' else 'on_demand_off' if scheduled_off and win['mode']=='on_demand' else 'offline')
   d.update(name=item['name'],ip=item['host'] or cfg_env.PRIVATE_IP or '127.0.0.1',active=state.get(k,{}).get('active',[]) if item['enabled'] else [],enabled=item['enabled'],interval=item['interval'],effective_interval=eff_interval,group=item['group'],schedule=schedule.normalize_schedule(item),scheduled_off=scheduled_off,schedule_active=win['active_off'],schedule_mode=win['mode'],schedule_label=win['label'],suppress=win['suppress'],power_state=power_state)
   d['hist']=list(c.execute("select t,json_extract(data,'$.busy'),json_extract(data,'$.ram'),json_extract(data,'$.rx'),json_extract(data,'$.tx') from samples where t>? and k=? order by t",(time.time()-21600,k)))
   data[k]=d
  hb={k:[t,ip] for k,t,ip in c.execute('select k,t,ip from heartbeats')}
  mac_names={m:n for m,n in c.execute('select mac,name from mac_names')}
  cfg=config()
  return json.dumps(dict(data=data,devices=dict(devices),hb=hb,mac_names=mac_names,events=list(c.execute('select t,msg from events order by t desc limit 50')),mail=cfg['smtp']['enabled'],pending=c.execute('select count(*) from queue').fetchone()[0],links=links(c,now-86400,now+1),traffic=list(c.execute('select day,k,rx,tx,first from traffic order by day desc limit 1500')),limits=cfg['limits'])).encode()
def require_valid(condition):
 if not condition:raise ValueError('invalid value')

def save_settings(cfg):
 import tempfile
 tmp=tempfile.NamedTemporaryFile('w',encoding='utf8',dir='.',delete=False)
 try:
  with tmp:json.dump(cfg,tmp,ensure_ascii=False,indent=2)
  os.replace(tmp.name,'settings.json')
 finally:
  Path(tmp.name).unlink(missing_ok=True)

def validate(payload):
 cfg=config();m=cfg['smtp']
 for key,lo,hi in [('hour',0,23),('days',2,90),('offline_checks',1,60),('high_checks',1,60)]:
  val=int(payload[key]);require_valid(lo<=val<=hi);cfg[key]=val
 for key in cfg['limits']:
  if key not in payload['limits']:continue
  v=float(payload['limits'][key]);require_valid(0<v<=(100 if key in ('loss','ram','disk','busy') else 100000));cfg['limits'][key]=v
 cfg['daily']=payload['daily'] is True
 cfg['nas']['containers']=[x.strip() for x in payload['containers'].split(',') if x.strip()]
 a=payload['smtp']
 for key in ('username','sender','host','security'):
  require_valid(isinstance(a[key],str) and not any(ch in a[key] for ch in '\r\n'));m[key]=a[key].strip()
 m['port']=int(a['port']);require_valid(0<m['port']<65536 and m['security'] in ('ssl','starttls'))
 require_valid(isinstance(a['recipients'],str) and not any(ch in a['recipients'] for ch in '\r\n'))
 m['recipients']=[x.strip() for x in a['recipients'].split(',') if x.strip()]
 m['enabled']=a['enabled'] is True
 if a.get('password'):m['password']=a['password']
 if m['enabled'] or payload.get('test'):
  require_valid(m['host'] and m['recipients'] and all(re.fullmatch(r'[^@,\s]+@[^@,\s]+',x) for x in [m['sender'],*m['recipients']]))
 return cfg
from nacl.public import PrivateKey,PublicKey,Box
webkey=PrivateKey.generate()
class Handler(BaseHTTPRequestHandler):
 def admin(self):
  return self.server.server_port==cfg_env.ADMIN and self.headers.get('Host')==f'127.0.0.1:{cfg_env.ADMIN}'
 def auth(self):
  auth='Basic '+base64.b64encode(b'admin:'+Path('password').read_bytes().strip()).decode()
  if not hmac.compare_digest(self.headers.get('Authorization','').encode(),auth.encode()):
   self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Observe"');self.end_headers();return False
  return True
 def reply(self,data,mime='application/json',code=200):
  self.send_response(code);self.send_header('Content-Type',mime+'; charset=utf-8')
  self.send_header('Cache-Control','no-store');self.send_header('X-Frame-Options','DENY');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
 def do_POST(self):
  if not self.admin() or self.headers.get('Origin')!='http://'+self.headers.get('Host','') or self.headers.get('Content-Type')!='application/json':return self.send_error(403)
  if self.path=='/devices':
   if not self.auth():return
   try:
    length=int(self.headers['Content-Length'])
    if not 0<length<32768:raise ValueError()
    result=fleet.change(json.loads(self.rfile.read(length)),read)
    return self.reply(json.dumps(result).encode())
   except Exception as exc:return self.reply(json.dumps(dict(error=str(exc) if type(exc)==ValueError and str(exc) else '请检查设备信息和 SSH 主机身份')).encode(),code=400)
  if self.path=='/mac-names':
   if not self.auth():return
   try:
    n=int(self.headers['Content-Length']);require_valid(0<n<4096)
    body=json.loads(self.rfile.read(n))
    mac=str(body.get('mac','')).strip().lower().replace('-',':')
    require_valid(re.fullmatch(r'([0-9a-f]{2}:){5}[0-9a-f]{2}',mac))
    name=str(body.get('name','')).strip()
    require_valid(len(name)<=64 and not any(ch in name for ch in '\r\n'))
   except Exception:return self.reply(b'{"error":"invalid"}',code=400)
   with db() as c:
    if name:c.execute('insert or replace into mac_names values(?,?,?)',(mac,name,int(time.time())))
    else:c.execute('delete from mac_names where mac=?',(mac,))
    c.commit()
    res={m:nm for m,nm in c.execute('select mac,name from mac_names')}
   return self.reply(json.dumps({'mac_names':res}).encode())
  if self.path!='/settings':return self.send_error(403)
  if not self.auth():return
  try:
   n=int(self.headers['Content-Length']);require_valid(0<n<32768)
   envelope=json.loads(self.rfile.read(n))
   box=Box(webkey,PublicKey(base64.b64decode(envelope['public'])))
   body=json.loads(box.decrypt(base64.b64decode(envelope['payload'])))
   if abs(time.time()-body['issued'])>86400:raise ValueError()
   cfg=validate(body)
   if not body.get('smtp',{}).get('password') and cfg['smtp']['password'] and any(cfg['smtp'][key]!=config()['smtp'][key] for key in ['host','port','username','security']):return self.reply(b'{"error":"password"}',code=400)
  except Exception:return self.reply(b'{"error":"invalid"}',code=400)
  if body.get('test'):
   try:send(cfg,'监控中心 · 测试邮件','SMTP 连接成功')
   except Exception as e:return self.reply(json.dumps({'error':type(e).__name__}).encode(),code=400)
  else:
   save_settings(cfg)
  self.reply(b'{}')
 def do_GET(self):
  if not self.auth():return
  if self.path=='/':return self.reply((root/'index.html').read_bytes().replace(b'admin=false',b'admin=true' if self.admin() else b'admin=false'),'text/html')
  if self.path=='/nacl.js':return self.reply((root/'nacl-fast.min.js' if (root/'nacl-fast.min.js').exists() else root.parent/'platform/frontend/dist/nacl.js').read_bytes(),'application/javascript')
  if self.path=='/data':return self.reply(api())
  if self.path=='/report':
   with db() as c:return self.reply(report(c,str(date.today()-timedelta(days=1))).encode(),'text/plain')
  if self.path=='/settings' and self.admin():
   cfg=config();cfg['public']=base64.b64encode(bytes(webkey.public_key)).decode();cfg['issued']=int(time.time());cfg['smtp']['stored']=bool(cfg['smtp'].pop('password',None));return self.reply(json.dumps(cfg).encode())
  self.send_error(404)
class PublicHandler(BaseHTTPRequestHandler):
 def log_message(self,fmt,*args):
  if len(args)>=2 and str(args[1]).startswith(('4','5')):super().log_message(fmt,*args)
 def send_text(self,code,body,mime='text/plain'):
  raw=body.encode() if isinstance(body,str) else body
  self.send_response(code);self.send_header('Content-Type',mime+'; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  if self.path=='/health':return self.send_text(200,'ok\n')
  self.send_text(404,'not found\n')
 def do_HEAD(self):
  if self.path=='/health':self.send_response(200);self.end_headers();return
  self.send_response(404);self.end_headers()
 def do_POST(self):
  if self.path!='/hb':return self.send_text(404,'not found\n')
  p=Path('hb_tokens.json')
  if not p.exists():return self.send_text(503,'not configured\n')
  auth=self.headers.get('Authorization','')
  if not auth.startswith('Bearer '):return self.send_text(401,'unauthorized\n')
  tok=auth[7:].strip()
  try:tokens=json.loads(p.read_text())
  except Exception:return self.send_text(500,'error\n')
  host=next((k for k,v in tokens.items() if v and hmac.compare_digest(tok,v)),None)
  if not host:return self.send_text(401,'unauthorized\n')
  info='{}'
  try:
   n=int(self.headers.get('Content-Length','0'))
   require_valid(0<=n<=1024)
   if n:info=json.dumps(json.loads(self.rfile.read(n)))
  except Exception:return self.send_text(400,'bad payload\n')
  with db() as c:
   source=self.client_address[0]
   if source=='127.0.0.1' and self.headers.get('X-Observe-Source'):
    import ipaddress
    try:
     source=str(ipaddress.ip_address(self.headers['X-Observe-Source']))
     payload=json.loads(info)
     ts=payload['ts']
     require_valid(payload['host']==host and type(ts)==int and abs(time.time()-ts)<=121)
     proof=hmac.digest(Path('password').read_bytes().strip(),f'hb:{host}:{ts}:{source}'.encode(),'sha256').hex()
     require_valid(hmac.compare_digest(proof,self.headers.get('X-Observe-Proof','')))
    except (ValueError,KeyError,TypeError):return self.send_text(400,'invalid source')
   c.execute('insert or replace into heartbeats values(?,?,?,?)',(host,int(time.time()),source,info))
   c.commit()
  self.send_text(200,'{"ok":true}\n','application/json')
if __name__=='__main__':
 threading.Thread(target=loop,daemon=True).start()
 pub=ThreadingHTTPServer(('127.0.0.1',cfg_env.HEARTBEAT),PublicHandler)
 threading.Thread(target=pub.serve_forever,daemon=True).start()
 admin=ThreadingHTTPServer(('127.0.0.1',cfg_env.ADMIN),Handler)
 threading.Thread(target=admin.serve_forever,daemon=True).start()
 ThreadingHTTPServer(('127.0.0.1',cfg_env.COLLECTOR),Handler).serve_forever()
