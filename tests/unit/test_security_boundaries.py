"""Defensive tests with isolated databases, synthetic responses and no external network."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def helper(monkeypatch):
    spec = importlib.util.spec_from_file_location('svcctl', ROOT / 'helpers/svcctl/svcctl.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'run_cmd', Mock())
    return module


@pytest.mark.parametrize('op', ['start', 'logs', 'enable'])
def test_protected_alias_and_invalid_target(helper, op):
    def request(name):
        return helper.handle(dict(kind='systemd', target=name, op=op))

    assert request('-invalid.service')['code'] == 400
    assert request('ufw.service')['code'] == 403
    helper.run_cmd.assert_not_called()
    for metadata in ('', 'Id=web.service\nNames=web.service ssh.service\nLoadState=loaded'):
        helper.run_cmd.return_value = (0, metadata, '')
        assert request('web.service')['code'] == 403
    assert all(call.args[0][1] == 'show' for call in helper.run_cmd.call_args_list)


def test_docker_control_pinned_to_id(helper, monkeypatch):
    request = dict(kind='docker', target='web', op='logs')
    assert helper.handle(request)['code'] == 403
    helper.run_cmd.assert_not_called()
    monkeypatch.setenv('OBSERVE_MANAGED_CONTAINERS', 'web')
    ident = 'a' * 64
    helper.run_cmd.side_effect = [(0, '/web ' + ident, ''), (0, 'log', '')]
    assert helper.handle(request)['logs'] == 'log'
    assert helper.run_cmd.call_args.args[0][-2:] == ['--', ident]


def test_pinned_dns_and_response_limits(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'platform/backend'))
    import ai_assist as ai
    import fleet
    import ddns

    with pytest.raises(ValueError):
        ai._validate_base_url('http://127.0.0.1:11434/v1')
    dns = Mock()
    monkeypatch.setattr(ai.socket, 'getaddrinfo', dns)
    pool = MagicMock()
    monkeypatch.setattr(ai.urllib3, 'HTTPSConnectionPool', pool)
    response = pool.return_value.urlopen.return_value
    response.headers = {}
    response.status = 200
    response.read.return_value = b'{}'
    url = 'https://api.example.org/v1/models'
    dns.return_value = [(0, 0, 0, '', ('1.1.1.1', 443)), (0, 0, 0, '', ('127.0.0.1', 443))]
    with pytest.raises(ai.requests.RequestException):
        ai._request(url, headers={}, timeout=2)
    pool.assert_not_called()
    with pytest.raises(ValueError):
        fleet.resolve_target('api.example.org', 22)
    dns.return_value = dns.return_value[:1]
    dns.reset_mock()
    assert ai._request(url, headers={}, timeout=2).json() == {}
    dns.assert_called_once()
    pool.assert_called_once_with('1.1.1.1', 443, server_hostname='api.example.org',
                                 assert_hostname='api.example.org', cert_reqs='CERT_REQUIRED')
    assert pool.return_value.urlopen.call_args.kwargs['redirect'] is False
    response.read.return_value = b'x' * (2 * 1024 * 1024 + 1)
    with pytest.raises(ai.requests.RequestException):
        ai._request(url, headers={}, timeout=2)
    response.status = 302
    with pytest.raises(ai.requests.RequestException):
        ai._request(url, headers={}, timeout=2)
    dns.return_value = [(0, 0, 0, '', ('10.0.0.2', 22))]
    with pytest.raises(ValueError):
        fleet.resolve_target('nas.example.org', 22)
    monkeypatch.setenv('OBSERVE_PRIVATE_SSH_TARGETS', 'nas.example.org:22')
    cmd = fleet.cmd(dict(id='nas', host='nas.example.org', port=22, user='reader'))
    assert cmd[-2] == '10.0.0.2' and '-oHostKeyAlias=nas.example.org' in cmd
    for value in ('-bad', 'bad\r\nname', 'bad..name'):
        with pytest.raises(ValueError):
            ddns.validate_domain(value)


def test_optimized_collector(tmp_path):
    env = dict(os.environ, OBSERVE_DATA_DIR=str(tmp_path), PYTHONPATH=str(ROOT / 'collector'))
    subprocess.run([sys.executable, '-O', '-c', r"""
import observe, io, json, hmac, time
from pathlib import Path
from unittest.mock import Mock, MagicMock
handler = Mock()
handler.path = '/mac-names'
handler.headers = {'Host':'local','Origin':'http://local','Content-Type':'application/json'}
for payload in (b'{"mac":"invalid","name":"test"}', b'x'*4096):
    handler.headers['Content-Length'] = str(len(payload))
    handler.rfile = io.BytesIO(payload)
    observe.Handler.do_POST(handler)
    handler.reply.assert_called_with(b'{"error":"invalid"}',code=400)
    handler.reply.reset_mock()
cfg = observe.config()
cfg.update(containers='', hour=1, days=7, offline_checks=2, high_checks=2)
cfg['smtp']['sender'] = 'test\r\ninvalid'
try:
    observe.validate(cfg)
except ValueError:
    pass
else:
    raise RuntimeError('SMTP validation was disabled')
Path('password').write_text('sample')
Path('hb_tokens.json').write_text('{"home":"test"}')
handler.path = '/hb'
handler.client_address = ('127.0.0.1', 1000)
ts = int(time.time())
payload = json.dumps(dict(host='home',ts=ts)).encode()
handler.headers = {'Authorization':'Bearer test','Content-Length':str(len(payload)),'X-Observe-Source':'192.0.2.1'}
for expected in (400,200):
    handler.rfile = io.BytesIO(payload)
    observe.PublicHandler.do_POST(handler)
    if handler.send_text.call_args.args[0] != expected:
        raise RuntimeError('unexpected heartbeat result')
    handler.headers['X-Observe-Proof'] = hmac.digest(b'sample',f'hb:home:{ts}:192.0.2.1'.encode(),'sha256').hex()
"""], cwd=tmp_path, env=env, check=True)


def test_personal_service_policy(helper, monkeypatch):
    import json
    monkeypatch.setenv('OBSERVE_SECURITY_PROFILE','personal')
    info = dict(Name='/web', Id='a'*64, HostConfig=dict(Privileged=False),
                Config=dict(Labels={'com.docker.compose.project':'site'}))
    helper.run_cmd.return_value = (0,json.dumps([info]),'')
    assert helper.control_target('docker','web') == info['Id']
    assert helper.control_target('docker','other') is None
    monkeypatch.setenv('OBSERVE_DOCKER_AUTO','0')
    assert helper.control_target('docker','web') is None
    monkeypatch.setenv('OBSERVE_COMPOSE_PROJECTS','site')
    assert helper.control_target('docker','web') == info['Id']
    info['HostConfig']['Privileged'] = True
    helper.run_cmd.return_value = (0,json.dumps([info]),'')
    assert helper.control_target('docker','web') is None
    monkeypatch.setenv('OBSERVE_LOG_UNITS','ssh.service')
    helper.run_cmd.return_value = (0,'Id=ssh.service\nLoadState=loaded\nNames=ssh.service','')
    assert helper.control_target('systemd','ssh.service',True) == 'ssh.service'
    assert helper.control_target('systemd','ssh.service') is None


def test_personal_networks_and_compression(monkeypatch):
    import gzip
    monkeypatch.syspath_prepend(str(ROOT / 'platform/backend'))
    import ai_assist as ai
    import fleet
    monkeypatch.setenv('OBSERVE_SECURITY_PROFILE','personal')
    monkeypatch.setenv('OBSERVE_AI_NETWORKS','')
    monkeypatch.setenv('OBSERVE_SSH_NETWORKS','192.168.1.0/24')
    dns = Mock(return_value=[(0,0,0,'',('192.168.1.8',9000))])
    monkeypatch.setattr(ai.socket,'getaddrinfo',dns)
    assert fleet.resolve_target('nas.lan',9000)=='192.168.1.8'
    pool=MagicMock()
    monkeypatch.setattr(ai.urllib3,'HTTPConnectionPool',pool)
    response=pool.return_value.urlopen.return_value
    response.status=200
    response.headers={'Content-Encoding':'gzip'}
    response.read.return_value=gzip.compress(b'{}')
    url=ai._validate_base_url('http://192.168.1.8:9000/v1')
    assert ai._request(url,headers={},timeout=2).json()=={}
    response.read.return_value=gzip.compress(b'x'*(2*1024*1024+1))
    with pytest.raises(ai.requests.RequestException):
        ai._request(url,headers={},timeout=2)
    monkeypatch.setenv('OBSERVE_AI_RESPONSE_MIB','3')
    assert len(ai._request(url,headers={},timeout=2).content)==2*1024*1024+1
    for address in ('192.168.2.1','169.254.169.254','127.0.0.1','1.1.1.1'):
        dns.return_value=[(0,0,0,'',(address,9000))]
        if address!='1.1.1.1':
            with pytest.raises(ValueError):
                fleet.resolve_target('nas.lan',9000)
        if address!='192.168.2.1':
            with pytest.raises(ai.requests.RequestException):
                ai._request(url,headers={},timeout=2)
    monkeypatch.setenv('OBSERVE_AI_PROXY','http://127.0.0.1:3128')
    proxy=MagicMock()
    monkeypatch.setattr(ai.urllib3,'ProxyManager',proxy)
    proxy.return_value.connection_from_host.return_value=pool.return_value
    ai._request('https://ai.example/v1',headers={},timeout=2)
    proxy.return_value.connection_from_host.assert_called_with('1.1.1.1',443,scheme='https')
    assert proxy.call_args.kwargs['assert_hostname']=='ai.example'
