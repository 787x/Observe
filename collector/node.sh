#!/bin/sh
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C
exec 2>/dev/null
if [ -f /etc/openwrt_release ]; then echo kind OpenWrt
elif [ -d /usr/trim ] || [ -f /etc/fnnas_release ]; then echo kind 飞牛NAS
elif [ -f /etc/os-release ]; then awk -F= '/^PRETTY_NAME=/{gsub(/"/,"",$2);print "kind",$2}' /etc/os-release
fi
echo host $(cat /proc/sys/kernel/hostname) $(uname -m) $(uname -r)
awk '/^cpu /{print "cpu",$2+$3+$4+$5+$6+$7+$8+$9,$5+$6} /^cpu[0-9]/{n++} END{print "cores",n}' /proc/stat
awk '/^MemTotal:/{t=$2}/^MemAvailable:/{a=$2}/^SwapTotal:/{s=$2}/^SwapFree:/{f=$2} END{print "mem",t,a,s,f}' /proc/meminfo
awk '{print "uptime",int($1)}' /proc/uptime
awk '{print "load",$1,$2,$3,$4}' /proc/loadavg
dev=$(ip route show default | awk 'NR==1{for(i=1;i<=NF;i++)if($i=="dev")print $(i+1)}')
dev=${OBSERVE_INTERFACE:-$dev}
[ -n "$dev" ] && echo net "$dev" $(cat /sys/class/net/$dev/statistics/rx_bytes) $(cat /sys/class/net/$dev/statistics/tx_bytes)
for f in /sys/class/thermal/thermal_zone*/temp; do [ -r "$f" ] && echo temp $(cat "$f"); done
df -Plk | awk '$6=="/" || $1~/^\/dev\// && $6!="/rom" && $6!~/docker|containers/ || $6~/^\/vol[0-9]+$/{print "disk",$6,$2,$3,$5}'
[ -r /tmp/dhcp.leases ] && echo leases $(wc -l </tmp/dhcp.leases)
[ -r /proc/sys/net/netfilter/nf_conntrack_count ] && echo nat $(cat /proc/sys/net/netfilter/nf_conntrack_count) $(cat /proc/sys/net/netfilter/nf_conntrack_max)
awk '/^md[0-9]+ /{d=$1} /\[[U_]+\]/{print "raid",d,$NF}' /proc/mdstat
awk '/^Name:/{n=$2} /^VmRSS:/{print $2,n}' /proc/[0-9]*/status | sort -rn | head -5 | awk '{print "proc",$0}'
if [ -S /var/run/docker.sock ]; then sudo -n /usr/bin/docker ps -a --format 'container {{.Names}} {{.Status}}'; fi
if command -v iwinfo >/dev/null; then
 for i in $(iwinfo | awk '/ESSID: "/ {print $1}'); do
  ss=$(iwinfo "$i" info | head -1 | sed 's/^[^"]*"//;s/"$//')
  iwinfo "$i" assoclist | OBS_DEV="$i" OBS_SSID="$ss" awk 'BEGIN{dev=ENVIRON["OBS_DEV"];ss=ENVIRON["OBS_SSID"];gsub(/[[:cntrl:]]/," ",ss);gsub(/[[:cntrl:]]/," ",dev)} NR==FNR && NF>=4 && $1~/^[0-9]+$/ {ip[tolower($2)]=$3;name[tolower($2)]=$4;next}
  $1~/^..:..:..:..:..:..$/{m=tolower($1);sig=$2}
  $1=="RX:"{rx=$2}
  $1=="TX:" && m!=""{print "wifi",dev,m,sig,rx,$2,(ip[m]?ip[m]:"-"),(name[m]?name[m]:"-"),ss;m=""}' /tmp/dhcp.leases -
 done
elif command -v python3 >/dev/null; then
python3 - <<'PY'
import subprocess as sp,glob,json,re,os
def run(*args):
 if not os.path.exists(args[0]):return ''
 return sp.run((['sudo','-n'] if os.getuid() and os.path.exists('/usr/bin/sudo') else [])+list(args),stdout=sp.PIPE,text=True,timeout=4).stdout
z=run('/usr/sbin/zpool','status','-LP')
for block in z.split('pool:')[1:]:
 def field(k):return next((r.strip().split(':',1)[1].strip() for r in block.splitlines() if r.strip().startswith(k+':')),'')
 print('pool',json.dumps(dict(pool=block.split()[0],status=field('state'),scan=field('scan'),errors=field('errors'),devices=re.findall(r'/dev/\S+',block),counts=next((r.split()[2:5] for r in block.splitlines() if r.strip().startswith(block.split()[0]+' ')),[]))))
for p in sorted(glob.glob('/dev/sd[a-z]')+glob.glob('/dev/nvme[0-9]*n[0-9]*')):
 try:
  if not re.fullmatch(r'/dev/(sd[a-z]|nvme[0-9]+n[0-9]+)',p):continue
  a=json.loads(run('/usr/sbin/smartctl','-n','standby','-a','-j',p))
  tbl=a.get('ata_smart_attributes',{}).get('table',[])
  d=dict(dev=p,model=a.get('model_name'),passed=a.get('smart_status',{}).get('passed'),temp=a.get('temperature',{}).get('current'),hours=a.get('power_on_time',{}).get('hours'),size=a.get('user_capacity',{}).get('bytes'),sleep='STANDBY' in str(a.get('smartctl')),attrs={str(x['id']):x['raw']['value'] for x in tbl if x['id'] in [5,184,187,197,198,199]},failing=[str(x['id']) for x in tbl if x.get('when_failed')])
  for x in a.get('ata_smart_self_test_log',{}).get('standard',{}).get('table',[]):
   k=x['type']['value']%128
   if k in (1,2):d.setdefault(('short','long')[k-1],[x['status']['string'],x.get('lifetime_hours')])
  print('smart',json.dumps(d))
 except Exception:print('smart',json.dumps(dict(dev=p,error=True)))
try:
 mounts=[r.split()[1] for r in open('/proc/mounts') if r.split()[2]=='btrfs' and re.match(r'^/vol\d+$',r.split()[1])]
 for mp in sorted(set(mounts)):
  out=run('/usr/bin/btrfs','device','stats',mp)
  st={}
  for line in out.splitlines():
   m=re.search(r'\.(\w+)\s+(\d+)$',line.strip())
   if m:st[m.group(1)]=int(m.group(2))
  if st:print('btrfs',json.dumps(dict(mount=mp,write=st.get('write_io_errs',0),read=st.get('read_io_errs',0),flush=st.get('flush_io_errs',0),corrupt=st.get('corruption_errs',0),gen=st.get('generation_errs',0))))
except Exception:pass
PY
fi
iface=${OBSERVE_IPV6_INTERFACE:-$dev}
if [ -n "$iface" ]; then
 ip -6 -o addr show dev "$iface" scope global | awk '$4~/^[23]/ && !/deprecated|tentative/ {split($4,z,"/"); print "global6",z[1]}'
fi
echo done
