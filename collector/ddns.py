import concurrent.futures, ipaddress, re, socket, ssl, subprocess, time

import observe_config as cfg_env
import json
records = json.loads(cfg_env.env.get('OBSERVE_DDNS_RECORDS','{}'))


def validate_domain(domain):
    if not isinstance(domain, str) or len(domain) > 253 or not all(
        re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', part)
        for part in domain.split('.')
    ):
        raise ValueError('无效域名')


def probe_web(domain, proto, port, ip6):
    validate_domain(domain)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('无效端口')
    res = dict(proto=proto, port=port, cert_ok=None, cert_days=None, cert_exp=None, cert_err='', http_code=None, web_ms=None, web_err='')
    target = ip6 or domain
    host_hdr = domain if (proto == 'https' and port == 443) or (proto == 'http' and port == 80) else f'{domain}:{port}'
    t0 = time.monotonic()
    sock = None
    try:
        infos = socket.getaddrinfo(target, port, socket.AF_INET6, socket.SOCK_STREAM)
        if not infos:
            res['web_err'] = '无 IPv6 地址'
            return res
        af, stype, sproto, _, sa = infos[0]
        sock = socket.socket(af, stype, sproto)
        sock.settimeout(4)
        sock.connect(sa)
        conn = sock
        if proto == 'https':
            ctx = ssl.create_default_context()
            conn = ctx.wrap_socket(sock, server_hostname=domain)
            cert = conn.getpeercert()
            exp = int(ssl.cert_time_to_seconds(cert['notAfter']))
            res['cert_ok'] = True
            res['cert_exp'] = exp
            res['cert_days'] = round((exp - time.time()) / 86400, 1)
        req = f'GET / HTTP/1.1\r\nHost: {host_hdr}\r\nUser-Agent: Observe/2\r\nConnection: close\r\n\r\n'.encode()
        conn.sendall(req)
        raw = conn.recv(512).decode('latin1', errors='ignore')
        res['web_ms'] = round((time.monotonic() - t0) * 1000)
        first = raw.splitlines()[0] if raw else ''
        m = re.match(r'HTTP/\S+\s+(\d{3})', first)
        if m:
            code = int(m.group(1))
            res['http_code'] = code
            if code >= 500:
                res['web_err'] = f'HTTP {code}'
        else:
            res['web_err'] = '响应异常'
        try:
            conn.close()
        except Exception:
            pass
    except ssl.SSLCertVerificationError:
        res['cert_ok'] = False
        res['cert_err'] = '证书校验失败'
    except ssl.SSLError:
        res['cert_ok'] = False
        res['cert_err'] = 'TLS 握手失败'
    except socket.timeout:
        res['web_err'] = '连接超时'
    except OSError:
        res['web_err'] = '连接失败'
    except Exception:
        res['web_err'] = '探测异常'
    finally:
        if sock:
            try:
                sock.close()
            except Exception:
                pass
    return res


def lookup(entry):
    sub, (label, proto, port) = entry
    domain = sub
    row = dict(domain=domain, label=label, values=[], error='')
    try:
        validate_domain(domain)
        res = subprocess.run(
            ['/usr/bin/dig', '+tries=1', '+timeout=2', '+noall', '+comments', '+answer', 'AAAA', domain + '.'],
            capture_output=True,
            text=True,
            timeout=4,
        )
        if res.returncode:
            raise OSError()
        status = re.search(r'status: (\w+)', res.stdout)
        if not status or status[1] != 'NOERROR':
            row['error'] = status[1] if status else '查询失败'
        for line in res.stdout.splitlines():
            a = line.split()
            if len(a) >= 5 and a[3] == 'AAAA':
                row['values'].append(str(ipaddress.IPv6Address(a[4])))
        if not row['values'] and not row['error']:
            row['error'] = '缺少 AAAA'
    except Exception:
        row['error'] = '查询失败'
    try:
        web = probe_web(domain, proto, port, row['values'][0] if row['values'] else None)
    except ValueError:
        return dict(row, proto=proto, port=port, error='无效域名或端口')
    row.update(web)
    return row


def collect(k, d):
    target = set()
    for value in d.get('global6', []):
        try:
            target.add(str(ipaddress.IPv6Address(value)))
        except (ValueError, TypeError):
            continue
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        d['dns'] = list(pool.map(lookup, records[k].items()))
    if d.get('ok'):
        for item in d['dns']:
            if not item['error']:
                if not target:
                    item['error'] = '设备无公网 IPv6'
                elif not set(item['values']) <= target:
                    item['error'] = '地址不匹配'
