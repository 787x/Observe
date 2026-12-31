"""Observe deployment for Debian/Ubuntu with systemd. Run via install.sh."""
import argparse
import base64
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import socket
import sys
import time
from urllib.parse import urlsplit

SRC = Path(__file__).resolve().parents[1]
ROOT = Path('/opt/observe')
CURRENT = ROOT/'current'
RELEASES = ROOT/'releases'
BACKUPS = ROOT/'backups'
ETC = Path('/etc/observe')
UNITS = Path('/etc/systemd/system')
SITE = Path('/etc/nginx/conf.d/observe.conf')
MARK = ROOT/'.observe-installer-v1'
MIN = {'collector','platform'}
STANDARD = MIN | {'history','numeric','svcctl','nginx'}
ALL = STANDARD | {'runner'}
PROFILES = {'minimal':MIN, 'standard':STANDARD, 'custom':set()}
MODES = ('local','private','ip','domain','external')
USERS = {'collector':'observe','platform':'observe-platform'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, **kw):
    return subprocess.run(list(map(str,args)),check=True,**kw)


def write(path, text, mode=0o600):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_name('.'+path.name+'.'+secrets.token_hex(6))
    with tmp.open('x') as f:
        f.write(text)
    tmp.chmod(mode)
    tmp.replace(path)


def read_env(path):
    values = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        k, eq, v = line.partition('=')
        k, v = k.strip(), v.strip()
        require(eq and re.fullmatch('OBSERVE_[A-Z0-9_]+', k), '无效配置键 '+k)
        if len(v)>=2 and v[0]==v[-1] and v[0] in "'\"":
            v = v[1:-1]
        if not k.startswith('OBSERVE_SMOKE_') and k not in ('OBSERVE_ENV_FILE','OBSERVE_WORKERS'):
            values[k[8:]] = v
    return values


def env_text(values, systemd=False):
    lines = []
    for key,val in sorted(values.items()):
        if systemd:
            val = '"' + val.replace('\\','\\\\').replace('"','\\"') + '"'
        lines.append('OBSERVE_'+key+'='+val+'\n')
    return ''.join(lines)


def ask(msg, default):
    return input(f'{msg} [{default}] ').strip() or default


def validate_policy(c):
    require(c.get('SECURITY_PROFILE','strict') in ('strict','personal'),'无效安全模式')
    require(c.get('WEB_PROFILE','auto') in ('auto','0'),'WEB_PROFILE 只接受 auto 或 0')
    for key in ('DOCKER_AUTO','AI_LOCAL','AI_LAN','SSH_LAN','AI_GZIP','AI_REUSE'):
        require(key not in c or c[key] in ('0','1'),key+' 只能为 0 或 1')
    for key,maximum in [('TOKEN_LIMIT',100000),('OAUTH_SOURCE_RPM',60000),('MAX_RPM',60000),('AI_RESPONSE_MIB',16)]:
        if key in c:
            require(1<=int(c[key])<=maximum,key+' 超出范围')
    for key in ('SSH_NETWORKS','AI_NETWORKS'):
        for cidr in filter(None,c.get(key,'').split(',')):
            ipaddress.ip_network(cidr)
    if c.get('AI_PROXY'):
        proxy=urlsplit(c['AI_PROXY'])
        require(proxy.scheme in ('http','https') and proxy.hostname and proxy.port!=0
                and proxy.username is None and proxy.path in ('','/') and not proxy.query and not proxy.fragment,
                'AI_PROXY 需要无凭据的 HTTP(S) 代理地址')


def check_key(managed,credentials,manifest=None):
    unit=managed/'observe-v2.service'
    key=credentials/'store-key'
    required=unit.exists() and 'store-key:' in unit.read_text()
    if not required and not (manifest and manifest.exists()):
        return
    require(not key.is_symlink() and key.is_file(),'缺失密钥，需配套恢复凭据')
    value=key.read_text().strip()
    require(re.fullmatch('[a-fA-F0-9]{64}',value),'主密钥格式错误')
    fingerprint=hashlib.sha256(bytes.fromhex(value)).hexdigest()
    if manifest and manifest.exists():
        require(manifest.read_text().strip()==fingerprint,'快照主密钥不匹配，停止恢复')
    return fingerprint


def compatibility(c,old):
    import sqlite3
    from contextlib import closing
    print('安全模式',c['SECURITY_PROFILE'],'· 设备令牌默认只写，读取需在应用授权中单独开启')
    if c['SECURITY_PROFILE']=='personal':
        print('请确认允许普通容器控制和内网访问，必要时通过单项配置收窄范围')
    if not old:
        return
    check_key(CURRENT/'managed',ETC/'credentials')
    # No DNS, external calls or secret material in the report.
    for part,path,filename in zip(USERS,old['paths'],('metrics.db','platform.db')):
        db=Path(path)/filename
        if part not in old['parts'] or not db.is_file() or db.is_symlink():
            continue
        try:
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as conn:
                tables={row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
                if 'managed_services' in tables:
                    names=[r[0] for r in conn.execute("select target from managed_services where kind='docker'")]
                    print('需核对自动授权或项目范围的容器',sum(n not in c.get('MANAGED_CONTAINERS','').split(',') for n in names))
                if 'permissions' in tables:
                    print('未开启监控读取的设备应用',sum(d.get('method')=='device' and not d.get('device_read')
                          for d in (json.loads(r[0]) for r in conn.execute('select config from permissions'))))
                if 'devices' in tables:
                    print('需核对 SSH 地址和端口的非静态设备',sum(not d.get('legacy') and bool(d.get('host'))
                          for d in (json.loads(r[0]) for r in conn.execute('select value from devices'))))
                if 'prefs' in tables:
                    row=conn.execute("select v from prefs where k='ai_config'").fetchone()
                    if row:
                        ai=json.loads(row[0])
                        print('需核对网络范围和代理的 AI 配置',len(ai.get('configs',ai.get('profiles',{}))))
        except (sqlite3.Error,ValueError,TypeError,AttributeError):
            print('未能检查',filename,'请手动核对配置')


def configure(args, old):
    saved = ETC/'observe.env'
    source = args.config or (saved if old else SRC/'.env')
    wizard = not source.exists() and not args.non_interactive and sys.stdin.isatty()
    require(source.is_file() or (not args.config and not old), '缺少配置 '+str(source))
    c = read_env(SRC/'.env.example')
    if old:
        c.update(read_env(saved))
    if source.is_file() and source != saved:
        c.update(read_env(source))
    if wizard:
        if not args.minimal and not args.component:
            c['PROFILE'] = ask('安装模式 minimal / standard / custom','standard')
            if c['PROFILE']=='custom':
                c['COMPONENTS'] = ask('组件，逗号分隔 '+','.join(sorted(ALL)), 'collector,platform')
        if args.component != ['runner']:
            c['ACCESS'] = ask('入口 local / private / ip / domain / external','local')
            if c['ACCESS']=='private':
                c['PRIVATE_ORIGIN'] = ask('私网地址','http://')
            if c['ACCESS'] in ('ip','domain','external'):
                c['PUBLIC_ORIGIN'] = ask('公网 HTTPS 地址','https://')
                if c['ACCESS']!='external':
                    c['TLS_MODE'] = ask('证书 auto / existing','auto')
                    if c['TLS_MODE']=='existing':
                        c['TLS_CERT_PATH'] = ask('证书绝对路径','')
                        c['TLS_KEY_PATH'] = ask('私钥绝对路径','')
                    else:
                        c['ACME_EMAIL'] = ask("同意 Let's Encrypt 服务条款后输入联系邮箱",'')
    profile = 'minimal' if args.minimal else c.get('PROFILE','standard')
    validate_policy(c)
    require(profile in PROFILES, '无效安装模式')
    parts = set(PROFILES[profile])
    if profile=='custom':
        parts.update(filter(None,c.get('COMPONENTS','').split(',')))
    if args.component:
        parts = set(old.get('parts',[])) | set(args.component)
    if old:
        parts.update(old['parts'])
        require(all(not Path(p).is_symlink() and Path(p).is_dir()
                    for k,p in zip(USERS,old['paths']) if k in old['parts']), '托管数据目录已丢失或被替换')
        if 'collector' in old['parts']:
            require((Path(old['paths'][0])/'password').is_file(), '原管理员密码缺失，停止升级')
    mode = c.get('ACCESS','local')
    require(mode in MODES, '无效访问模式')
    if mode not in ('private','local') and not c.get('PUBLIC_ORIGIN'):
        raise ValueError('请设置 OBSERVE_PUBLIC_ORIGIN')
    if mode != 'local':
        parts.add('platform')
        if mode!='external':
            parts.add('nginx')
    if parts & {'svcctl','numeric','nginx'}:
        parts.add('platform')
    if parts & {'platform','history'}:
        parts.add('collector')
    require(parts and parts <= ALL, '无效组件')
    if 'runner' in parts:
        if wizard:
            c['AGENT_ENDPOINT'] = ask('Agent HTTPS 轮询地址',c.get('AGENT_ENDPOINT',''))
        require(c.get('AGENT_ENDPOINT','').startswith('https://') and (ETC/'credentials/token').is_file(),
                'Runner 需要 HTTPS 地址和 /etc/observe/credentials/token')
    paths = [c['DATA_DIR'],c['PLATFORM_DATA_DIR']]
    for p in paths:
        require(re.fullmatch(r'/var/lib/observe(?:[-_][a-zA-Z0-9_-]+)?',p) and not Path(p).is_symlink(),
                '数据目录须为独立的 /var/lib/observe 或 /var/lib/observe-* 实目录')
    require(len(set(paths))==2 and (not old or paths==old['paths']), '数据目录不能重复或原地变更')
    ports = [int(c[k+'_PORT']) for k in ('COLLECTOR','COLLECTOR_ADMIN','HEARTBEAT','PLATFORM')]
    require(len(set(ports+[13142]))==5 and all(1024<=p<=65535 for p in ports),'端口冲突或超出范围')
    for k,p in zip(('COLLECTOR','COLLECTOR_ADMIN','HEARTBEAT','PLATFORM'),ports):
        c[k+'_PORT']=str(p)
    if mode in ('domain','ip','external'):
        u = urlsplit(c['PUBLIC_ORIGIN'])
        host = u.hostname or ''
        require(u.scheme=='https' and re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9-]+)*',host)
                and len(host)<254 and u.netloc==host+(f':{u.port}' if u.port else '') and
                not (u.path or u.query or u.fragment), '请输入 HTTPS Origin，无路径或尾斜线')
        c['PUBLIC_HOST']=host
        if mode!='external':
            require(u.port is None, '内置公网入口使用标准 443 端口')
            if mode=='ip':
                require(ipaddress.IPv4Address(host).is_global,'需要公网 IPv4 地址')
            else:
                require('.' in host and not host.split('.')[-1].isdigit(),'请输入有效域名')
            require(c.get('TLS_MODE') in ('auto','existing'),'证书模式须为 auto 或 existing')
            if c['TLS_MODE']=='auto':
                require(re.fullmatch(r'[^@\s]+@[^@\s]+',c.get('ACME_EMAIL','')), '自动签发需要 ACME 联系邮箱')
                base='/etc/letsencrypt/live/observe-'+host
                c.update(TLS_CERT_PATH=base+'/fullchain.pem',TLS_KEY_PATH=base+'/privkey.pem')
            for key in ('TLS_CERT_PATH','TLS_KEY_PATH'):
                require(re.fullmatch('/[a-zA-Z0-9_./-]+',c[key]), '证书路径无效')
    if mode=='private':
        u=urlsplit(c['PRIVATE_ORIGIN'])
        ip=ipaddress.IPv4Address(u.hostname)
        require(any(ip in ipaddress.ip_network(net) for net in
                    ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','100.64.0.0/10'))
                and u.port and u.port>=1024 and c['PRIVATE_ORIGIN']==f'http://{ip}:{u.port}',
                '私网入口需要 http://私网IPv4:端口，端口至少 1024')
        c['PRIVATE_IP']=str(ip)
    for key in ('SSH_TARGETS','LINKS','DDNS_RECORDS'):
        require(isinstance(json.loads(c[key]),dict),key+' 需要 JSON 对象')
    for node,target in json.loads(c['SSH_TARGETS']).items():
        require(node!='ecs' and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_-]{0,31}',node)
                and isinstance(target,str) and re.fullmatch(r'[\w][\w.-]*@[\w.:_-]+',target),
                'SSH_TARGETS 中的节点或地址无效')
    c.update(PROFILE='custom',COMPONENTS=','.join(sorted(parts)),ACCESS=mode)
    return c,dict(parts=sorted(parts), paths=paths, mode=mode)


def conflicts(old, state):
    owned=set(old.get('units',[]))
    candidates = [UNITS/p.name for p in (SRC/'deploy/systemd').iterdir() if p.name not in owned]
    candidates += [Path('/opt/observe-v2'), Path('/etc/nginx/sites-enabled/observe'),
                   Path('/etc/nginx/sites-available/observe'),Path('/opt/observe-runner')]
    if not old:
        if not MARK.is_file() or MARK.read_text()!='observe-v1\n':
            candidates.append(ROOT)
        candidates += [ETC/name for name in ('observe.env','runtime.env','network.env','runner.env')]
        candidates += [Path('/var/lib/observe'),Path('/var/lib/observe-v2')]
    if not old.get('site') and state['mode'] in ('ip','domain','private'):
        candidates.append(SITE)
    for name,p in zip(USERS,state['paths']):
        if name not in old.get('parts',[]):
            candidates.append(Path(p))
    found={str(p) for p in candidates if p.exists() or p.is_symlink()}
    for p in (ROOT,RELEASES,BACKUPS,ETC,ETC/'credentials'):
        if p.is_symlink():
            found.add(str(p))
    for base in ('/lib/systemd/system','/usr/lib/systemd/system','/run/systemd/system'):
        found.update(str(p) for p in Path(base).glob('observe*') if p.name not in owned)
    if old:
        for p in (UNITS/n for n in owned):
            if p.is_symlink() or (p.exists() and p.read_bytes()!=(CURRENT/'managed'/p.name).read_bytes()):
                found.add(str(p))
        if old.get('site') and (SITE.is_symlink() or
                (SITE.exists() and SITE.read_bytes()!=(CURRENT/'managed/nginx.conf').read_bytes())):
            found.add(str(SITE))
    require(not found,'检测到未托管部署或手工修改，停止写入：'+', '.join(sorted(found)))


def preflight(c,state,old):
    # Existing managed listeners are allowed to keep their ports until cutover.
    def listeners(parts, values):
        ports=set()
        if 'collector' in parts:
            ports.update(int(values[k+'_PORT']) for k in ('COLLECTOR','COLLECTOR_ADMIN','HEARTBEAT'))
        if 'platform' in parts:
            ports.update([13142,int(values['PLATFORM_PORT'])])
        return ports
    busy=listeners(old['parts'],read_env(CURRENT/'managed/observe.env')) if old else set()
    for port in listeners(state['parts'],c)-busy:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',port))
    if state['mode']=='private':
        u=urlsplit(c['PRIVATE_ORIGIN'])
        with socket.socket() as sock:
            sock.bind((u.hostname,0))
    if state['mode'] in ('domain','ip') and not shutil.which('nginx'):
        for port in (80,443):
            with socket.socket() as sock:
                sock.bind(('0.0.0.0',port))
    if state['mode'] in ('domain','ip','private') and shutil.which('nginx'):
        config=run('nginx','-T',capture_output=True,text=True).stdout
        host=c['PRIVATE_IP'] if state['mode']=='private' else c['PUBLIC_HOST']
        for block in config.split('# configuration file ')[1:]:
            if block.startswith(str(SITE)+':'):
                continue
            for names in re.findall(r'(?m)^\s*server_name\s+([^;]+);',block):
                require(host not in names.split(),'已有 Nginx 站点使用此地址，请选择外部代理')
    if old:
        size=sum(int(run('du','-sb',p,capture_output=True).stdout.split()[0])
                 for part,p in zip(USERS,old['paths']) if part in old['parts'])
        require(shutil.disk_usage(ROOT).free>size*2,'备份与恢复空间不足')


def render(template, values):
    return re.sub('@([A-Z_]+)@',lambda m:values[m[1]],template.read_text())


def prepare_files(release, c, state):
    parts=set(state['parts'])
    mode=state['mode']
    auto=mode in ('ip','domain') and c['TLS_MODE']=='auto'
    files=release/'managed'
    files.mkdir(mode=0o700)
    write(files/'observe.env',env_text(c))
    active=c.copy()
    active['WEB_PROFILE']='1' if 'platform' in parts and c.get('WEB_PROFILE','auto')=='auto' else '0'
    if mode not in ('ip','domain','external'):
        active.update(PUBLIC_ORIGIN='',PUBLIC_HOST='',TLS_CERT_PATH='',TLS_KEY_PATH='')
    if mode!='private':
        active['PRIVATE_ORIGIN']=''
    write(files/'runtime.env',env_text(active,True))
    write(files/'network.env',env_text({k:v for k,v in active.items() if k in
          ('PUBLIC_ORIGIN','PUBLIC_HOST','PRIVATE_IP','PLATFORM_PORT','MANAGED_CONTAINERS','SECURITY_PROFILE','WEB_PROFILE','DOCKER_AUTO',
           'COMPOSE_PROJECTS','LOG_UNITS','LOG_CONTAINERS')},True))
    write(files/'runner.env',env_text({'AGENT_ENDPOINT':c['AGENT_ENDPOINT']},True))
    groups={'history':'observe-history','numeric':'observe-work','svcctl':'observe-svcctl'}
    extra=' '.join(g for k,g in groups.items() if k in parts)
    creds={'observe':Path(c['DATA_DIR'])/'password'}
    if 'platform' in parts:
        creds['store-key']=ETC/'credentials/store-key'
    optional=['mail','pulse','hb-local','run-hosts','nas-key','nas-hosts']
    for node in json.loads(c['SSH_TARGETS']):
        require(re.fullmatch('[a-zA-Z0-9_-]{1,32}',node),'无效节点 ID')
        optional.append('run-'+node)
    for key in optional:
        p=ETC/'credentials'/key
        if p.is_file():
            creds[key]=p
    values=dict(DATA=c['DATA_DIR'],PLATFORM=c['PLATFORM_DATA_DIR'],PORT=c['PLATFORM_PORT'],
                HEARTBEAT=c['HEARTBEAT_PORT'],HOST=c.get('PUBLIC_HOST',''),
                KEY=c['TLS_KEY_PATH'],CERT=c['TLS_CERT_PATH'],
                CREDENTIALS='\n'.join(f'LoadCredential={k}:{v}' for k,v in creds.items()),
                GROUPS='SupplementaryGroups='+extra if extra else '')
    units={}
    for template in (release/'deploy/systemd').iterdir():
        name=template.name
        component=name.split('.')[0].rstrip('@').removeprefix('observe').lstrip('-')
        component={'':'collector','v2':'platform','renew-alert':'renew'}.get(component,component)
        if component in parts or (auto and component=='renew'):
            text=render(template,values)
            write(files/name,text,0o644)
            units[name]='[Install]' in text
    state.update(units=units,site=mode in ('private','domain','ip'),auto=auto)
    if state['site']:
        if mode=='private':
            addr=urlsplit(c['PRIVATE_ORIGIN'])
            values.update(IP=addr.hostname,PRIVATE_PORT=str(addr.port),AUTHORITY=addr.netloc)
        template='private' if mode=='private' else 'observe'
        site=render(release/f'deploy/nginx/{template}.conf.template',values)
        if mode=='domain' and c.get('PUBLIC_IPV6')=='1':
            site=site.replace(' listen 80;', ' listen 80;\n listen [::]:80;')
            site=site.replace(' listen 443 ssl;', ' listen 443 ssl;\n listen [::]:443 ssl;')
        write(files/'nginx.conf',site)
    write(files/'state.json',json.dumps(state))


def setup(state):
    parts=set(state['parts'])
    packages=['ca-certificates','python3-venv','openssh-client','openssl','iproute2',
              'iputils-ping','dnsutils','procps']
    if 'platform' in parts and not (shutil.which('npm') and shutil.which('node')):
        packages += ['nodejs','npm']
    if state['mode'] in ('private','ip','domain') and not shutil.which('nginx'):
        packages.append('nginx')
    run('apt-get','update')
    run('apt-get','install','-y','--no-install-recommends',*packages,
        env=dict(os.environ,DEBIAN_FRONTEND='noninteractive'))
    for group in ('observe-history','observe-work','observe-svcctl'):
        run('groupadd','-f','--system',group)
    for name,user in USERS.items():
        if name not in parts:
            continue
        if subprocess.call(['id','-u',user],stdout=subprocess.DEVNULL):
            run('useradd','--system','--user-group','--no-create-home','--shell','/usr/sbin/nologin',user)
        require(run('id','-u',user,capture_output=True).stdout.strip()!=b'0','服务账户不能为 root')
    for p in (ROOT,RELEASES,ETC,BACKUPS,ETC/'credentials'):
        p.mkdir(exist_ok=True)
        p.chmod(0o755 if p in (ROOT,RELEASES) else 0o700)


def build(release,state,c):
    release.mkdir(mode=0o755)
    parts=set(state['parts'])
    # Only ship application sources. Never copy the archive, databases or local .env.
    for folder in ('collector','helpers','platform/backend','deploy/systemd','deploy/nginx'):
        for p in (SRC/folder).rglob('*'):
            if not p.is_file() or p.is_symlink() or '__pycache__' in p.parts:
                continue
            if not (p.suffix in ('.py','.sh','.html','.service','.timer','.socket','.template')
                    or p.name in ('requirements.txt','settings.example.json')):
                continue
            target=release/p.relative_to(SRC)
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(p.read_bytes().replace(b'\r\n',b'\n'))
    shutil.copyfile(SRC/'observe_config.py',release/'observe_config.py')
    if 'collector' in parts:
        run(sys.executable,'-m','venv',release/'venv')
        py=release/'venv/bin/python'
        requirements=['-r','collector/requirements.txt']
        if 'platform' in parts:
            requirements+=['-r','platform/backend/requirements.txt']
        run(py,'-m','pip','install','--only-binary=:all:','-c',SRC/'deploy/python-constraints.txt',*requirements,cwd=release)
        run(py,'-B','-c','import observe_config, nacl',cwd=release,
            env={'PATH':os.environ['PATH'],**{'OBSERVE_'+k:v for k,v in c.items()}})
        front=release/'platform/frontend'
        front.mkdir(parents=True,exist_ok=True)
        if 'platform' in parts:
            for name in ('package.json','package-lock.json','index.html','classic.mjs','vite.config.js'):
                shutil.copyfile(SRC/'platform/frontend'/name,front/name)
            for name in ('src','public'):
                shutil.copytree(SRC/'platform/frontend'/name,front/name)
            # npm and Vite execute project code. Give them only a temporary build tree.
            import tempfile
            with tempfile.TemporaryDirectory(dir=release) as directory:
                work=Path(directory)
                build_dir=work/'platform/frontend'
                shutil.copytree(front,build_dir)
                (work/'collector').mkdir()
                shutil.copyfile(release/'collector/index.html',work/'collector/index.html')
                for path in [work,*work.rglob('*')]:
                    shutil.chown(path,user='nobody',group='nogroup')
                env={'HOME':directory,'PATH':os.environ['PATH']}
                opts=dict(user='nobody',group='nogroup',extra_groups=[],cwd=build_dir,env=env)
                version=run('node','-p','process.versions.node',capture_output=True,text=True,**opts).stdout
                major,minor,*_=map(int,version.split('.'))
                if not (major>22 or major==22 and minor>=12 or major==20 and minor>=19):
                    arch=run('node','-p','process.arch',capture_output=True,text=True,**opts).stdout.strip()
                    require(arch in ('x64','arm64','arm','ppc64','s390x'),'请安装受支持的 Node.js')
                    run('npm','install','--prefix',work/'tools','--ignore-scripts','--no-audit','--no-fund',
                        f'node-linux-{arch}@22.24.0',**opts)
                    env['PATH']=str(work/'tools/node_modules/.bin')+':'+env['PATH']
                run('npm','ci','--include=dev','--ignore-scripts','--no-audit','--no-fund',**opts)
                run('npm','run','build',**opts)
                run('node','--check','dist/monitor.js',**opts)
                dist=build_dir/'dist'
                require(dist.resolve()==dist and all(not p.is_symlink() and (p.is_file() or p.is_dir())
                        for p in dist.rglob('*')),'前端构建产物包含非法路径')
                shutil.copytree(dist,front/'dist')
        else:
            # Standalone collector settings need only TweetNaCl.
            import urllib.request
            import tarfile
            entry=json.loads((SRC/'platform/frontend/package-lock.json').read_text())['packages']['node_modules/tweetnacl']
            with urllib.request.urlopen(entry['resolved'],timeout=45) as res:
                blob=res.read()
            require('sha512-'+base64.b64encode(hashlib.sha512(blob).digest()).decode()==entry['integrity'],'TweetNaCl 校验失败')
            import io
            with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
                (release/'collector/nacl-fast.min.js').write_bytes(archive.extractfile('package/nacl-fast.min.js').read())
    prepare_files(release,c,state)


def reload_nginx():
    run('nginx','-t')
    run('systemctl','enable','nginx')
    run('systemctl','reload-or-restart','nginx')


def issue(c, state):
    host=c['PUBLIC_HOST']
    if state['auto']:
        acme=ETC/'acme'
        client=acme/'bin/certbot'
        if not (acme/'.ready').exists():
            run(sys.executable,'-m','venv',acme)
            run(acme/'bin/python','-m','pip','install','--only-binary=:all:','-r',SRC/'deploy/acme-requirements.txt')
            write(acme/'.ready','ok')
        webroot=Path('/var/www/observe-acme')
        webroot.mkdir(parents=True,exist_ok=True)
        spec=['--ip-address',host,'--preferred-profile','shortlived'] if state['mode']=='ip' else ['-d',host]
        ipv6=' listen [::]:80;' if state['mode']=='domain' and c.get('PUBLIC_IPV6')=='1' else ''
        previous=SITE.read_text() if SITE.exists() else ''
        # Preserve any running HTTPS listener while serving only ACME on port 80.
        # Replace only our managed HTTP block, keeping the TLS listener intact.
        http=re.compile(r'(?ms)^server\s*\{\s*listen 80;.*?^\}')
        temporary=http.sub('',previous)
        if temporary!=previous or f'server_name {host};' not in previous:
            write(SITE,temporary+f"""
server {{
 listen 80;{ipv6}
 server_name {host};
 location ^~ /.well-known/acme-challenge/ {{ root {webroot}; }}
 location / {{ return 404; }}
}}
""")
        try:
            reload_nginx()
            run(client,'certonly','--non-interactive','--agree-tos','--email',c['ACME_EMAIL'],
                '--webroot','-w',webroot,'--cert-name','observe-'+host,'--keep-until-expiring',*spec)
        finally:
            if previous:
                write(SITE,previous)
            else:
                SITE.unlink(missing_ok=True)
            reload_nginx()
    check='-checkip' if state['mode']=='ip' else '-checkhost'
    cert=c['TLS_CERT_PATH']
    run('openssl','x509','-in',cert,'-noout','-checkend','0')
    result=run('openssl','x509','-in',cert,'-noout',check,host,capture_output=True)
    require(b'does match' in result.stdout,'证书与访问地址不符')
    require(run('openssl','x509','-in',cert,'-pubkey','-noout',capture_output=True).stdout==
            run('openssl','pkey','-in',c['TLS_KEY_PATH'],'-passin','pass:','-pubout',capture_output=True).stdout,
            '证书与私钥不匹配')


def load(release):
    return json.loads((release/'managed/state.json').read_text())


def enabled(state):
    return [n for n,on in state.get('units',{}).items() if on]


def stop(state,partial=False):
    if partial:
        # Unknown units are normal before daemon-reload. A running unit must stop.
        for name in enabled(state)+[n for n in ('observe-history.service','observe-renew.service') if n in state['units']]:
            try:
                run('systemctl','stop',name,capture_output=True)
            except subprocess.CalledProcessError:
                status=subprocess.run(['systemctl','is-active',name],capture_output=True,text=True)
                require(status.stdout.strip() in ('inactive','failed','unknown'),'无法停止 '+name)
        return
    names=enabled(state)
    if names:
        run('systemctl','stop',*names)
    for name in ('observe-history.service','observe-renew.service'):
        if name in state.get('units',{}):
            run('systemctl','stop',name)


def snapshot(release, state):
    dest=BACKUPS/str(time.time_ns())
    dest.mkdir(mode=0o700)
    for part,p in zip(USERS,state['paths']):
        if part in state['parts']:
            require(Path(p).is_dir() and not Path(p).is_symlink(), '缺失数据目录 '+p)
            run('cp','-a','--reflink=auto',p,dest/part)
    run('cp','-a',ETC/'credentials',dest/'credentials')
    run('cp','-a',release/'managed',dest/'managed')
    fingerprint=check_key(dest/'managed',dest/'credentials')
    if fingerprint:
        write(dest/'key.sha256',fingerprint)
    write(dest/'release',release.name)
    return dest


def restore(backup,state):
    check_key(backup/'managed',backup/'credentials',backup/'key.sha256')
    pairs=[(backup/part,Path(p)) for part,p in zip(USERS,state['paths']) if part in state['parts']]
    pairs.append((backup/'credentials',ETC/'credentials'))
    release=(backup/'release').read_text()
    require(release.isdigit(),'无效备份标识')
    pairs.append((backup/'managed',RELEASES/release/'managed'))
    staged=[]
    swapped=[]
    try:
        for source,path in pairs:
            require(source.is_dir() and not source.is_symlink() and not path.is_symlink(),'备份不完整')
            tmp=path.with_name(path.name+'.restore-'+secrets.token_hex(8))
            staged.append((tmp,path))
            run('cp','-a','--reflink=auto',source,tmp)
        for tmp,path in staged:
            prior=path.with_name(path.name+'.prior-'+secrets.token_hex(8)) if path.exists() else None
            if prior:
                path.rename(prior)
            swapped.append((path,prior))
            tmp.rename(path)
    except BaseException:
        for path,prior in reversed(swapped):
            if path.exists():
                path.rename(path.with_name(path.name+'.failed-'+secrets.token_hex(8)))
            if prior:
                prior.rename(path)
        raise
    finally:
        for tmp,_ in staged:
            if tmp.is_dir():
                shutil.rmtree(tmp,ignore_errors=True)
    for _,prior in swapped:
        if prior:
            shutil.rmtree(prior)


def seed(state,created=None):
    for part,p in zip(USERS,state['paths']):
        if part not in state['parts']:
            continue
        path=Path(p)
        if not path.exists():
            path.mkdir(mode=0o700)
            if created is not None:
                created.append(path)
        shutil.chown(path,user=USERS[part],group=USERS[part])
        path.chmod(0o700)
        if part=='collector':
            for name,value in [('password',secrets.token_urlsafe(24)+'\n'),
                               ('settings.json',(SRC/'collector/settings.example.json').read_text())]:
                if not (path/name).exists():
                    write(path/name,value)
                    shutil.chown(path/name,user='observe',group='observe')


def health(state,c):
    def get(port,path,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',int(port),timeout=3)
        try:
            conn.request('GET',path,headers=headers or {})
            r=conn.getresponse()
            require(r.status==200,'健康检查失败 '+path)
            return r.read()
        finally:
            conn.close()
    for retry in range(25):
        try:
            for unit in enabled(state):
                run('systemctl','is-active','--quiet',unit)
            if 'collector' in state['parts']:
                pw=(Path(c['DATA_DIR'])/'password').read_bytes().strip()
                auth=base64.b64encode(b'admin:'+pw).decode()
                require('devices' in json.loads(get(c['COLLECTOR_PORT'],'/data',{'Authorization':'Basic '+auth})),'采集器未就绪')
                require(get(c['HEARTBEAT_PORT'],'/health').strip()==b'ok','心跳服务未就绪')
            if 'platform' in state['parts']:
                require(b'id="app"' in get(c['PLATFORM_PORT'],'/'),'平台未就绪')
            return
        except (OSError,ValueError,subprocess.CalledProcessError,http.client.HTTPException):
            if retry==24:
                raise
            time.sleep(1)


def switch(target, previous):
    state=load(target)
    files=target/'managed'
    for name in set(previous.get('units',{}))-set(state['units']):
        if previous['units'][name]:
            if (UNITS/name).exists():
                run('systemctl','disable',name)
        (UNITS/name).unlink(missing_ok=True)
    for name in state['units']:
        write(UNITS/name,(files/name).read_text(),0o644)
    for p in files.glob('*.env'):
        write(ETC/p.name,p.read_text())
    link=ROOT/'.next'
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(CURRENT)
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now',*enabled(state))
    health(state,read_env(files/'observe.env'))
    if state['site']:
        write(SITE,(files/'nginx.conf').read_text())
    elif previous.get('site'):
        SITE.unlink(missing_ok=True)
    if state['site'] or previous.get('site'):
        reload_nginx()


def transaction(target,old_release,rollback=None):
    old=load(old_release) if old_release else {}
    new=load(target)
    saved=None
    changed=False
    created=[]
    try:
        if old:
            stop(old)
            saved=snapshot(old_release,old)
        if rollback:
            restore(rollback,new)
        else:
            seed(new,created)
            key=ETC/'credentials/store-key'
            if 'platform' in new['parts'] and not key.exists():
                if 'platform' in old.get('parts',[]):
                    require('store-key:' not in (old_release/'managed/observe-v2.service').read_text(),
                            '缺失密钥，需配套恢复凭据')
                write(key,secrets.token_hex(32))
        changed=True
        switch(target,old)
        if rollback:
            # Keep the safety snapshot, but never select it as the next backward step.
            write(saved/'forward-only','1')
            for part,p in zip(USERS,old['paths']):
                if part in old['parts'] and part not in new['parts']:
                    Path(p).rename(Path(p+'.retired-'+saved.name))
    except BaseException as failure:
        try:
            if changed:
                stop(new,partial=True)
            if old:
                print('切换失败，恢复上一版本',file=sys.stderr)
                if saved:
                    restore(saved,old)
                switch(old_release,new if changed else old)
                if saved:
                    shutil.rmtree(saved)
            for path in created:
                if path.is_dir() and not path.is_symlink():
                    path.rename(path.with_name(path.name+'.failed-'+target.name))
        except BaseException as recovery:
            raise RuntimeError(f'部署失败 ({failure})，恢复未完成 ({recovery})，保留快照 {saved}') from recovery
        raise


def rollback_candidates(current):
    return sorted((p for p in BACKUPS.iterdir() if p.name.isdigit() and (p/'release').is_file()
                   and not (p/'forward-only').exists() and (p/'release').read_text().isdigit()
                   and int((p/'release').read_text())<int(current.name)),reverse=True)


def prune():
    releases=sorted((p for p in RELEASES.iterdir() if p.name.isdigit()),reverse=True)
    keep={CURRENT.resolve()}
    backups=sorted((p for p in BACKUPS.iterdir() if p.name.isdigit() and (p/'release').exists()),reverse=True)
    # Preserve older rollback points before redundant or forward-only snapshots.
    older=rollback_candidates(CURRENT.resolve())
    backups=older+[p for p in backups if p not in older]
    for b in backups[:3]:
        keep.add(RELEASES/(b/'release').read_text())
    for p in releases:
        if len(keep)<3:
            keep.add(p)
        if p not in keep:
            shutil.rmtree(p)
    for b in backups[3:]:
        shutil.rmtree(b)


def main():
    parser=argparse.ArgumentParser(description='Observe 安装、升级与回滚')
    parser.add_argument('--non-interactive',action='store_true')
    parser.add_argument('--config',type=Path)
    parser.add_argument('--check','--compat-check',action='store_true',help='只检查配置、旧部署与组件，不修改系统')
    parser.add_argument('--yes',action='store_true',help='确认回滚并覆盖当前数据')
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument('--minimal',action='store_true')
    actions.add_argument('--upgrade',action='store_true')
    actions.add_argument('--rollback',action='store_true')
    actions.add_argument('--component',choices=sorted(ALL),action='append')
    args=parser.parse_args()
    os.umask(0o022)
    if not args.check:
        require(os.geteuid()==0 and Path('/run/systemd/system').exists() and shutil.which('apt-get'),
                '需要 root、systemd 和 apt-get')
        lock=os.open('/run/observe-install.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        import fcntl
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    installed=MARK.is_file() and MARK.read_text()=='observe-v1\n'
    old_release=CURRENT.resolve() if installed and CURRENT.is_symlink() else None
    require(not old_release or old_release.parent==RELEASES,'current 路径异常')
    old=load(old_release) if old_release else {}
    if args.rollback or args.upgrade:
        require(old,'没有可升级的托管版本')
    if args.rollback:
        copies=rollback_candidates(old_release)
        require(copies,'没有可恢复的快照')
        backup=copies[0]
        target=RELEASES/(backup/'release').read_text()
        require(target.parent==RELEASES and target.is_dir(),'找不到对应版本')
        check_key(backup/'managed',backup/'credentials',backup/'key.sha256')
        proposed=load(target)
        conflicts(old,proposed)
        print('回滚到',target.name,'将覆盖数据库，丢失备份后的写入。')
        if args.check:
            return
        require(args.yes or (not args.non_interactive and input('输入 ROLLBACK 确认：')=='ROLLBACK'),'取消回滚')
        transaction(target,old_release,backup)
        prune()
        print('回滚完成')
        return
    c,state=configure(args,old)
    conflicts(old,state)
    compatibility(c,old)
    preflight(c,state,old)
    print('组件：',','.join(state['parts']),'入口：',state['mode'])
    if args.check:
        return
    if not installed:
        ROOT.mkdir()
        write(MARK,'observe-v1\n')
    setup(state)
    release=RELEASES/str(time.time_ns())
    build(release,state,c)
    fallback=configure_tls(release,c,state,old)
    transaction(release,old_release)
    prune()
    print('已部署',release.name,'配置文件',ETC/'observe.env')
    if 'collector' in state['parts']:
        print('管理员密码文件：',Path(c['DATA_DIR'])/'password')
    if 'platform' in state['parts']:
        print('本机入口：http://127.0.0.1:'+c['PLATFORM_PORT'])
        if state['mode'] in ('external','ip','domain'):
            print('请先从本机配置 TOTP 并选择公网验证策略，或提供邮件凭据。')
    if fallback:
        print('公网未启用。修复域名、端口或证书问题后重跑安装器。')
        sys.exit(2)


def configure_tls(release,c,state,old):
    if state['mode'] in ('ip','domain'):
        try:
            issue(c,state)
        except (OSError,ValueError,subprocess.CalledProcessError) as error:
            if old or not state['auto']:
                raise
            print('首次自动签发失败，保留本机入口：',error,file=sys.stderr)
            shutil.rmtree(release/'managed')
            state['mode']='local'
            prepare_files(release,c,state)
            return True
    return False


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as exc:
        sys.exit('部署失败：'+str(exc))

