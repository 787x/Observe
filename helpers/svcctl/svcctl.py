#!/usr/bin/python3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as cfg_env
"""Privileged allow/deny-checked service control helper for Observe V2.

Communicates via stdin/stdout JSON over a systemd-activated Unix socket.
"""
import json
import re
import subprocess

PUBLIC_IP = cfg_env.env.get('OBSERVE_PUBLIC_HOST') or cfg_env.urlsplit(cfg_env.PUBLIC).hostname or ''
TAILSCALE_IP = cfg_env.PRIVATE_IP

UNIT_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9@_.-]{0,119}\.service$')
DOCKER_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$')
PORT_RE = re.compile(r'(?:(\d+\.\d+\.\d+\.\d+)|\[([^\]]+)\]):(\d+)$')
PID_RE = re.compile(r'pid=(\d+)')

PROTECTED_UNITS = frozenset({
    'ufw.service', 'apparmor.service', 'fail2ban.service', 'firewalld.service',
    'nftables.service', 'auditd.service', 'observe-runner.service',
    'observe-v2.service',
    'observe.service',
    'nginx.service',
    'tailscaled.service',
    'ssh.service',
    'sshd.service',
    'docker.service',
    'containerd.service',
    'dbus.service',
    'chrony.service',
    'chronyd.service',
    'polkit.service',
    'rsyslog.service',
    'cron.service',
    'atd.service',
    'networking.service',
    'networkd-dispatcher.service',
    'aegis.service',
    'aliyun.service',
    'cloudmonitor.service',
    'hbrclient.service',
    'hbrclientupdater.service',
    'multipathd.service',
    'udisks2.service',
    'tuned.service',
    'ModemManager.service',
    'unattended-upgrades.service',
    'snapd.service',
    'fwupd.service',
    'sysstat.service',
    'e2scrub_reap.service',
})

PROTECTED_PREFIXES = (
    'systemd-',
    'getty@',
    'serial-getty@',
    'user@',
    'user-runtime-dir@',
    'infra-',
    'observe-svcctl',
    'observe-numeric',
    'observe-history',
    'observe-acme',
    'observe-renew',
    'cloud-',
    'dpkg-',
    'apt-',
    'dbus-',
    'plymouth-',
    'snapd.',
)

NOISE_UNITS = frozenset({
    'rc-local.service',
    'rescue.service',
    'emergency.service',
    'finalrd.service',
    'setvtrgb.service',
    'grub-common.service',
    'grub-initrd-fallback.service',
    'apport.service',
    'irqbalance.service',
    'open-iscsi.service',
    'iscsi.service',
    'iscsid.service',
    'lvm2-monitor.service',
    'dm-event.service',
    'blk-availability.service',
    'ufw.service',
    'console-setup.service',
    'keyboard-setup.service',
    'apparmor.service',
    'rsyslog.service',
    'syslog.service',
    'kdump-tools.service',
    'kmod-static-nodes.service',
    'ldconfig.service',
    'vmtoolsd.service',
    'bt-panel.service',
})


def is_protected(kind, target):
    if kind == 'systemd':
        if target in PROTECTED_UNITS:
            return True
        return any(target.startswith(p) for p in PROTECTED_PREFIXES)
    return target not in cfg_env.env.get('OBSERVE_MANAGED_CONTAINERS', '').split(',')


def protected_unit(unit, info):
    canonical = info.get('Id')
    names = info.get('Names', '').split()
    return (info.get('LoadState') != 'loaded' or not names
            or not valid_target('systemd', canonical)
            or any(is_protected('systemd', name) for name in [unit, canonical, *names]))


def automatic_container(info):
    labels = (info.get('Config') or {}).get('Labels') or {}
    projects = cfg_env.env.get('OBSERVE_COMPOSE_PROJECTS', '').split(',')
    project = labels.get('com.docker.compose.project')
    host = info.get('HostConfig') or {}
    return bool((cfg_env.personal('DOCKER_AUTO') or (project and project in projects))
                and host.get('Privileged') is False and not host.get('CapAdd')
                and not host.get('Devices') and host.get('PidMode') != 'host'
                and not any(m.get('Source','').endswith('/docker.sock') for m in info.get('Mounts', [])))


def control_target(kind, target, logs=False):
    log_key = 'LOG_UNITS' if kind == 'systemd' else 'LOG_CONTAINERS'
    log_grant = logs and target in cfg_env.env.get('OBSERVE_' + log_key, '').split(',')
    restricted = is_protected(kind, target) and not log_grant
    if restricted and kind == 'docker':
        if not (cfg_env.personal('DOCKER_AUTO') or cfg_env.env.get('OBSERVE_COMPOSE_PROJECTS')):
            return None
        rc, out, _ = run_cmd(['docker','container','inspect','--',target], timeout=6)
        if rc:
            return None
        info = json.loads(out)[0]
        if (info.get('Name') == '/' + target and automatic_container(info)
                and re.fullmatch('[a-f0-9]{64}', info.get('Id',''))):
            return info['Id']
        return None
    if restricted:
        return None
    if kind == 'systemd':
        rc, out, _ = run_cmd(['systemctl', 'show', '--property=Id,Names,LoadState', '--', target], timeout=6)
        info = dict(line.split('=', 1) for line in out.splitlines() if '=' in line)
        if not rc and (not protected_unit(target, info) or
                       (log_grant and info.get('Id') == target and info.get('LoadState') == 'loaded')):
            return info['Id']
    else:
        # Bind authorization to the exact container name and act on the immutable ID.
        rc, out, _ = run_cmd(['docker', 'container', 'inspect', '--format', '{{.Name}} {{.Id}}', '--', target], timeout=6)
        name, _, ident = out.strip().partition(' ')
        if not rc and name == '/' + target and re.fullmatch('[a-f0-9]{64}', ident):
            return ident
    return None


def valid_target(kind, target):
    if not isinstance(target, str):
        return False
    if kind == 'systemd':
        return bool(UNIT_RE.fullmatch(target))
    if kind == 'docker':
        return bool(DOCKER_RE.fullmatch(target))
    return False


def run_cmd(cmd, timeout=15):
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            text=True,
            errors='replace',
        )
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, '', 'command timed out'
    except OSError as e:
        return 127, '', str(e)


def collect_infra_proxies():
    """Map local 127.0.0.1:<port> to Tailscale http://<private-host>:<ts_port>."""
    proxies = {}
    root = Path('/etc/systemd/system')
    if not root.is_dir():
        return proxies
    for svc in root.glob('infra-*.service'):
        m_name = re.fullmatch(r'infra-(\d+)\.service', svc.name)
        if not m_name:
            continue
        ts_port = int(m_name.group(1))
        try:
            text = svc.read_text(errors='ignore')
        except OSError:
            continue
        m_dst = re.search(r'systemd-socket-proxyd\s+127\.0\.0\.1:(\d+)', text)
        if m_dst:
            local_port = int(m_dst.group(1))
            proxies[local_port] = ts_port
    return proxies


def collect_listening_ports():
    """Return dict pid -> sorted unique list of {proto, addr, port}."""
    rc, out, _ = run_cmd(['ss', '-tulpn'], timeout=5)
    by_pid = {}
    if rc != 0:
        return by_pid
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue
        proto = parts[0]
        local = parts[4]
        local_clean = local.split('%')[0]
        m = PORT_RE.search(local_clean)
        if not m:
            continue
        addr = m.group(1) or m.group(2) or ''
        port = int(m.group(3))
        pids = [int(x) for x in PID_RE.findall(line)]
        for pid in pids:
            entry = dict(proto=proto, addr=addr, port=port)
            lst = by_pid.setdefault(pid, [])
            if entry not in lst:
                lst.append(entry)
    return by_pid


def cgroup_pids(cgroup_rel):
    pids = set()
    if not cgroup_rel:
        return pids
    p = Path('/sys/fs/cgroup' + cgroup_rel) / 'cgroup.procs'
    try:
        for line in p.read_text().splitlines():
            if line.strip().isdigit():
                pids.add(int(line.strip()))
    except OSError:
        pass
    return pids


def pid_rss_bytes(pid):
    if not pid or pid <= 0:
        return None
    try:
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                kb = int(line.split()[1])
                return kb * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def infer_links(ports, proxies):
    """Infer clickable http/https links from listening ports and infra proxies."""
    links = []
    seen_urls = set()

    def add(url, label, scope):
        if url not in seen_urls and len(links) < 6:
            seen_urls.add(url)
            links.append(dict(url=url, label=label, scope=scope))

    tcp_ports = [p for p in ports if p['proto'] == 'tcp']
    for p in tcp_ports:
        addr, port = p['addr'], p['port']
        if port in (22, 53, 323, 32977):
            continue
        if addr == '127.0.0.1':
            if port in proxies:
                ts_port = proxies[port]
                TAILSCALE_IP and add(f'http://{TAILSCALE_IP}:{ts_port}', '私网 Tailscale', 'private')
            if port == cfg_env.port('PLATFORM',13020):
                PUBLIC_IP and add(f'https://{PUBLIC_IP}', '公网 HTTPS', 'public')
        elif addr in ('0.0.0.0', '::', '*'):
            if port == 443:
                PUBLIC_IP and add(f'https://{PUBLIC_IP}', '公网 HTTPS', 'public')
            elif port == 80:
                PUBLIC_IP and add(f'http://{PUBLIC_IP}', '公网 HTTP', 'auto')
            else:
                TAILSCALE_IP and add(f'http://{TAILSCALE_IP}:{port}', f'私网 :{port}', 'private')
                PUBLIC_IP and add(f'http://{PUBLIC_IP}:{port}', f'公网 :{port}', 'auto')
        elif addr == TAILSCALE_IP:
            TAILSCALE_IP and add(f'http://{TAILSCALE_IP}:{port}', f'私网 :{port}', 'private')
    return links


def inspect_systemd(unit, ports_by_pid, proxies):
    props = [
        'LoadState', 'ActiveState', 'SubState', 'UnitFileState',
        'Description', 'MainPID', 'MemoryCurrent', 'ActiveEnterTimestamp',
        'ControlGroup', 'Id', 'Names',
    ]
    rc, out, _ = run_cmd(
        ['systemctl', 'show', '--no-pager', '--property=' + ','.join(props), '--', unit],
        timeout=6,
    )
    info = {}
    if rc == 0:
        for line in out.splitlines():
            if '=' in line:
                k, v = line.split('=', 1)
                info[k] = v
    load_state = info.get('LoadState', 'not-found')
    active_state = info.get('ActiveState', 'unknown')
    sub_state = info.get('SubState', '')
    unit_file_state = info.get('UnitFileState', '')
    pid = int(info.get('MainPID', '0') or 0)
    mem_raw = info.get('MemoryCurrent', '')
    memory = None
    if mem_raw.isdigit() and int(mem_raw) < (1 << 60):
        memory = int(mem_raw)

    pids = cgroup_pids(info.get('ControlGroup', ''))
    if pid > 0:
        pids.add(pid)
    if memory is None and pids:
        total_rss = sum(r for r in (pid_rss_bytes(x) for x in pids) if r)
        if total_rss > 0:
            memory = total_rss

    ports = []
    for p in pids:
        for entry in ports_by_pid.get(p, []):
            if entry not in ports:
                ports.append(entry)
    ports.sort(key=lambda x: (x['proto'], x['port'], x['addr']))

    return dict(
        kind='systemd',
        target=unit,
        exists=load_state != 'not-found',
        active=active_state == 'active',
        state=active_state,
        sub=sub_state,
        enabled=unit_file_state in ('enabled', 'enabled-runtime', 'static', 'generated'),
        unit_file_state=unit_file_state,
        description=info.get('Description', ''),
        pid=pid if pid > 0 else None,
        memory=memory,
        started=info.get('ActiveEnterTimestamp', ''),
        ports=ports,
        suggested_links=infer_links(ports, proxies),
        protected=protected_unit(unit, info),
    )


def inspect_docker(name, ports_by_pid, proxies):
    rc, out, _ = run_cmd(['docker', 'container', 'inspect', '--', name], timeout=6)
    if rc != 0:
        return dict(
            kind='docker',
            target=name,
            exists=False,
            active=False,
            state='not-found',
            sub='',
            enabled=False,
            unit_file_state='',
            description='',
            pid=None,
            memory=None,
            started='',
            ports=[],
            suggested_links=[],
            protected=True,
        )
    try:
        arr = json.loads(out)
        c = arr[0] if arr else {}
    except Exception:
        c = {}
    st = c.get('State') or {}
    cfg = c.get('Config') or {}
    hc = c.get('HostConfig') or {}
    net = c.get('NetworkSettings') or {}
    pid = int(st.get('Pid') or 0)
    running = bool(st.get('Running'))
    status = st.get('Status', 'unknown')
    health = (st.get('Health') or {}).get('Status', '')
    restart_policy = (hc.get('RestartPolicy') or {}).get('Name', '')

    ports = []
    cpids = {pid} if pid > 0 else set()
    if pid > 0:
        try:
            for line in Path(f'/proc/{pid}/cgroup').read_text().splitlines():
                if line.startswith('0::'):
                    cpids |= cgroup_pids(line[3:].strip())
        except OSError:
            pass
    for p in cpids:
        for entry in ports_by_pid.get(p, []):
            if entry not in ports:
                ports.append(entry)
    for k, bindings in (net.get('Ports') or {}).items():
        if not bindings:
            continue
        proto = 'udp' if k.endswith('/udp') else 'tcp'
        for b in bindings:
            hp = b.get('HostPort')
            hi = b.get('HostIp') or '0.0.0.0'
            if hp and str(hp).isdigit():
                entry = dict(proto=proto, addr=hi, port=int(hp))
                if entry not in ports:
                    ports.append(entry)
    ports.sort(key=lambda x: (x['proto'], x['port'], x['addr']))

    return dict(
        kind='docker',
        target=name,
        exists=True,
        active=running,
        state='active' if running else status,
        sub=health or status,
        enabled=restart_policy in ('always', 'unless-stopped'),
        unit_file_state=restart_policy or 'no',
        description=cfg.get('Image', ''),
        pid=pid if pid > 0 else None,
        memory=pid_rss_bytes(pid) if running else None,
        started=st.get('StartedAt', '') if running else '',
        ports=ports,
        suggested_links=infer_links(ports, proxies),
        protected=(is_protected('docker', name) and not automatic_container(c)) or c.get('Name') != '/' + name,
    )


def discover_all(ports_by_pid, proxies):
    discovered = []
    seen = set()

    # 1. Custom systemd units in /etc/systemd/system and running non-noise units
    units = set()
    etc_sys = Path('/etc/systemd/system')
    if etc_sys.is_dir():
        for p in etc_sys.glob('*.service'):
            if not p.is_symlink() or not str(p.resolve()).endswith('/dev/null'):
                units.add(p.name)
    rc, out, _ = run_cmd(
        ['systemctl', 'list-units', '--type=service', '--all', '--no-pager', '--no-legend', '--plain'],
        timeout=6,
    )
    if rc == 0:
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0].endswith('.service'):
                units.add(parts[0])

    for u in sorted(units):
        if u in NOISE_UNITS or not valid_target('systemd', u):
            continue
        if any(u.startswith(p) for p in PROTECTED_PREFIXES):
            continue
        # Skip low-level OS services unless they are key core services
        if u in PROTECTED_UNITS and u not in (
            'observe-v2.service', 'observe.service', 'nginx.service',
            'tailscaled.service', 'docker.service',
        ):
            continue
        if ('systemd', u) in seen:
            continue
        seen.add(('systemd', u))
        info = inspect_systemd(u, ports_by_pid, proxies)
        if not info['exists']:
            continue
        # Skip inactive/exited generic Ubuntu package services not in /etc/systemd/system
        if not info['active'] and not (etc_sys / u).exists():
            continue
        base = u[:-8]
        discovered.append(dict(
            id=re.sub(r'[^a-z0-9_-]+', '-', base.lower()).strip('-') or 'svc',
            name=base,
            group_name='核心基础' if info['protected'] else '业务服务',
            note=info['description'][:80],
            readonly=info['protected'],
            links=info['suggested_links'],
            **info,
        ))

    # 2. Docker containers (including stopped)
    rc, out, _ = run_cmd(['docker', 'ps', '-a', '--format', '{{.Names}}'], timeout=6)
    if rc == 0:
        for line in out.splitlines():
            cname = line.strip()
            if not cname or not valid_target('docker', cname):
                continue
            if ('docker', cname) in seen:
                continue
            seen.add(('docker', cname))
            info = inspect_docker(cname, ports_by_pid, proxies)
            discovered.append(dict(
                id=re.sub(r'[^a-z0-9_-]+', '-', cname.lower()).strip('-') or 'container',
                name=cname,
                group_name='Docker 容器',
                note=info['description'][:80],
                readonly=info['protected'],
                links=info['suggested_links'],
                **info,
            ))

    return discovered


def handle(req):
    op = req.get('op')
    if op == 'inspect':
        items = req.get('items')
        if not isinstance(items, list) or len(items) > 60:
            return dict(ok=False, code=400, error='invalid items')
        ports_by_pid = collect_listening_ports()
        proxies = collect_infra_proxies()
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            kind, target = it.get('kind'), it.get('target')
            if not valid_target(kind, target):
                continue
            if kind == 'systemd':
                out.append(inspect_systemd(target, ports_by_pid, proxies))
            else:
                out.append(inspect_docker(target, ports_by_pid, proxies))
        return dict(ok=True, items=out)

    if op == 'discover':
        ports_by_pid = collect_listening_ports()
        proxies = collect_infra_proxies()
        return dict(ok=True, items=discover_all(ports_by_pid, proxies))

    kind = req.get('kind')
    target = req.get('target')
    if not valid_target(kind, target):
        return dict(ok=False, code=400, error='invalid target')

    if op not in ('logs', 'start', 'stop', 'restart', 'enable', 'disable'):
        return dict(ok=False, code=400, error='invalid operation')
    resolved = control_target(kind, target, op == 'logs')
    if not resolved:
        return dict(ok=False, code=403, error='protected or unresolved service')
    if op == 'logs':
        try:
            lines = max(1, min(200, int(req.get('lines', 80))))
        except (TypeError, ValueError):
            lines = 80
        if kind == 'systemd':
            rc, out, err = run_cmd(
                ['journalctl', '-u', resolved, '-n', str(lines), '--no-pager', '-o', 'short-iso'],
                timeout=10,
            )
            text = out if out else err
        else:
            rc, out, err = run_cmd(
                ['docker', 'logs', '--tail', str(lines), '--timestamps', '--', resolved],
                timeout=10,
            )
            text = (out + ('\n' + err if err else '')).strip()
        if len(text) > 65536:
            text = '...(truncated)\n' + text[-65536:]
        return dict(ok=(rc == 0), logs=text, error='' if rc == 0 else err[:300])

    if op in ('start', 'stop', 'restart', 'enable', 'disable'):
        if kind == 'docker':
            if op in ('enable', 'disable'):
                return dict(ok=False, code=400, error='autostart toggle only supported for systemd')
            rc, _, err = run_cmd(['docker', op, '--', resolved], timeout=20)
        else:
            rc, _, err = run_cmd(['systemctl', op, '--', resolved], timeout=20)
        ports_by_pid = collect_listening_ports()
        proxies = collect_infra_proxies()
        item = inspect_systemd(target, ports_by_pid, proxies) if kind == 'systemd' else inspect_docker(target, ports_by_pid, proxies)
        return dict(ok=(rc == 0), code=200 if rc == 0 else 500, error=err.strip()[:400], item=item)

    return dict(ok=False, code=400, error='unknown op')


def main():
    try:
        raw = sys.stdin.buffer.readline(32768)
        if not raw:
            print(json.dumps(dict(ok=False, code=400, error='empty request')))
            return
        req = json.loads(raw.decode('utf-8'))
        if not isinstance(req, dict):
            print(json.dumps(dict(ok=False, code=400, error='invalid json')))
            return
        res = handle(req)
        print(json.dumps(res, ensure_ascii=False))
    except Exception as e:
        print(json.dumps(dict(ok=False, code=500, error=str(e)[:300])))


if __name__ == '__main__':
    main()
