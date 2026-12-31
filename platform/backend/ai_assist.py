"""AI natural-language configuration assistant with multi-profile management, connection testing, and scheduled checks."""
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse
import ipaddress
import zlib
import observe_config as policy
import socket
import urllib3
import json
import math
import os
import re
import secrets
import sys
import threading
import time
import flask as f
import requests

_collector_dir = Path(__file__).resolve().parents[2] / 'collector'
if _collector_dir.is_dir() and str(_collector_dir) not in sys.path:
    sys.path.insert(0, str(_collector_dir))

import schedule as sched_mod
import endpoints as ep_mod
import mcp_gateway as mcp_mod
import execution as ex_mod
import flows as flows_mod
import events as events_mod
import security as sec_mod

CONFIG_KEY = 'ai_config'
REQUEST_TIMEOUT = 90
TEST_TIMEOUT = 25
MAX_CONFIGS = 30
MAX_INTERVAL_MINUTES = 525600  # 1 year (no 1440-minute cap)

PROVIDERS = {
    'openai': {
        'id': 'openai',
        'label': 'OpenAI 兼容',
        'base_url': 'https://api.openai.com/v1',
        'protocols': ['chat', 'responses'],
        'default_protocol': 'chat',
        'reasoning_levels': ['default', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh'],
        'key_url': '',
        'key_label': '',
        'supports_chatgpt_oauth': True,
        'docs_note': '支持任意 OpenAI 兼容服务（OpenAI、Azure、OneAPI、Ollama、vLLM 等），支持 Chat Completions 与 Responses API。',
    },
    'deepseek': {
        'id': 'deepseek',
        'label': 'DeepSeek',
        'base_url': 'https://api.deepseek.com/v1',
        'protocols': ['chat', 'responses'],
        'default_protocol': 'chat',
        'reasoning_levels': ['default', 'none', 'low', 'medium', 'high', 'max'],
        'key_url': 'https://platform.deepseek.com/api_keys',
        'key_label': '前往 DeepSeek 控制台获取 API Key',
        'supports_chatgpt_oauth': False,
        'docs_note': '官方适配 DeepSeek V4（deepseek-flash / deepseek-v4-pro）与 deepseek-reasoner：自动映射 thinking 与 reasoning_effort（medium 自动映射为 high），多轮对话自动剥离历史 reasoning_content 防止 400 错误。',
    },
    'mimo': {
        'id': 'mimo',
        'label': 'Xiaomi MiMo',
        'base_url': 'https://api.xiaomimimo.com/v1',
        'protocols': ['chat', 'responses'],
        'default_protocol': 'chat',
        'reasoning_levels': ['default', 'none', 'low', 'medium', 'high'],
        'key_url': 'https://mimo.mi.com/platform/console/api-keys',
        'key_label': '前往 Xiaomi MiMo 开放平台获取 API Key',
        'supports_chatgpt_oauth': False,
        'docs_note': '官方适配小米 MiMo（原生支持 Chat Completions 与 Responses API；Token Plan 订阅用户可将 Base URL 改为 https://token-plan-cn.xiaomimimo.com/v1）。',
    },
}

VALID_PROTOCOLS = ('chat', 'responses')
VALID_AUTH_MODES = ('api_key', 'chatgpt_oauth')
VALID_REASONING_LEVELS = ('default', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
VALID_MONITOR_MODES = ('interval', 'daily_time')
VALID_MONITOR_SCOPES = ('active', 'all')

_NON_CHAT_MODEL_RE = re.compile(
    r'(?:^|[-_/.:])('
    r'tts|asr|stt|whisper|transcribe|transcription|speech|audio|voice|realtime|'
    r'embed|embedding|embeddings|rerank|reranker|bge|'
    r'dall-?e|imagen|flux|sdxl|stable-diffusion|gpt-image|image-gen|image|cogview|wanx|kolors|'
    r'sora|video|cogvideo|kling|veo|'
    r'moderation|omni-moderation|'
    r'babbage|davinci|curie|ada|text-similarity|text-search|code-search'
    r')(?:$|[-_/.:\d])',
    re.IGNORECASE,
)

_THINK_TAG_RE = re.compile(r'<think>([\s\S]*?)</think>', re.IGNORECASE)
_TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')

LIMIT_FIELDS = {
    'busy': (1, 100),
    'ram': (1, 100),
    'disk': (1, 100),
    'hot': (20, 130),
    'drive': (20, 100),
    'loss': (1, 100),
    'latency': (1, 10000),
    'quota': (1, 1000000),
    'offline_checks': (1, 100),
    'high_checks': (1, 100),
}

ENV_ALLOWED_KEYS = {
    'OBSERVE_PUBLIC_ORIGIN',
    'OBSERVE_PRIVATE_ORIGIN',
    'OBSERVE_PRIVATE_IP',
    'OBSERVE_PUBLIC_HOST',
    'OBSERVE_PLATFORM_PORT',
    'OBSERVE_COLLECTOR_PORT',
    'OBSERVE_COLLECTOR_ADMIN_PORT',
    'OBSERVE_HEARTBEAT_PORT',
    'OBSERVE_DATA_DIR',
    'OBSERVE_PLATFORM_DATA_DIR',
    'OBSERVE_TLS_CERT_PATH',
    'OBSERVE_TLS_KEY_PATH',
    'OBSERVE_SSH_TARGETS',
    'OBSERVE_DDNS_RECORDS',
    'OBSERVE_LINKS',
    'OBSERVE_PING_TARGETS',
    'OBSERVE_NAS_SSH_TARGET',
    'OBSERVE_NAS_STORE_ROOT',
    'OBSERVE_AGENT_ENDPOINT',
    'OBSERVE_INTERFACE',
    'OBSERVE_IPV6_INTERFACE',
    'OBSERVE_PROFILE',
    'OBSERVE_COMPONENTS',
    'OBSERVE_ACCESS',
    'OBSERVE_TLS_MODE',
    'OBSERVE_ACME_EMAIL',
}

ENV_JSON_KEYS = ('OBSERVE_SSH_TARGETS', 'OBSERVE_DDNS_RECORDS', 'OBSERVE_LINKS')

_check_lock = threading.Lock()
_config_lock = threading.Lock()
_app_ref = None


def init(app, _sql, _rows, _get, _put, _log, _data):
    global sql, rows, get, put, log, data_fn, _app_ref
    sql, rows, get, put, log, data_fn = _sql, _rows, _get, _put, _log, _data
    _app_ref = app
    app.add_url_rule('/api/ai/config', 'ai_config', config_endpoint, methods=['GET', 'POST'])
    app.add_url_rule('/api/ai/models', 'ai_models', models_endpoint, methods=['POST'])
    app.add_url_rule('/api/ai/test', 'ai_test', test_endpoint, methods=['POST'])
    app.add_url_rule('/api/ai/generate', 'ai_generate', generate_endpoint, methods=['POST'])
    if os.getenv('OBSERVE_WORKERS') == '1':
        threading.Thread(target=_monitor_worker, args=(app,), daemon=True).start()


def is_chat_model(model_id):
    if not isinstance(model_id, str):
        return False
    mid = model_id.strip()
    if not mid:
        return False
    if _NON_CHAT_MODEL_RE.search(mid):
        return False
    return True


def _default_health():
    return {
        'status': 'unknown',  # unknown | ok | error
        'last_checked': 0,
        'ms': 0,
        'error': '',
        'fail_count': 0,
        'alerted': False,
    }


def _default_monitor():
    return {
        'enabled': False,
        'schedule_mode': 'interval',  # interval | daily_time
        'interval_minutes': 60,
        'daily_times': ['08:00'],
        'timezone': 'Asia/Shanghai',
        'last_slot': '',
        'scope': 'active',  # active | all
        'notify_home': True,
        'notify_email': False,
    }


def _normalize_health(raw):
    base = _default_health()
    if not isinstance(raw, dict):
        return base
    if raw.get('status') in ('unknown', 'ok', 'error'):
        base['status'] = raw['status']
    for k in ('last_checked', 'ms', 'fail_count'):
        try:
            base[k] = max(0, int(raw.get(k, 0)))
        except (TypeError, ValueError):
            pass
    base['error'] = str(raw.get('error') or '')[:300]
    base['alerted'] = bool(raw.get('alerted', False))
    return base


def _normalize_monitor(raw):
    base = _default_monitor()
    if not isinstance(raw, dict):
        return base
    base['enabled'] = bool(raw.get('enabled', False))
    if raw.get('schedule_mode') in VALID_MONITOR_MODES:
        base['schedule_mode'] = raw['schedule_mode']
    try:
        iv = int(raw.get('interval_minutes', 60))
        base['interval_minutes'] = max(5, min(MAX_INTERVAL_MINUTES, iv))
    except (TypeError, ValueError):
        pass
    dts = raw.get('daily_times')
    if isinstance(dts, list):
        clean_times = sorted({str(t).strip() for t in dts if isinstance(t, str) and _TIME_RE.fullmatch(t.strip())})[:12]
        if clean_times:
            base['daily_times'] = clean_times
    tz = str(raw.get('timezone') or 'Asia/Shanghai').strip()
    try:
        sched_mod.resolve_tz(tz)
        base['timezone'] = tz
    except ValueError:
        pass
    base['last_slot'] = str(raw.get('last_slot') or '')[:32]
    if raw.get('scope') in VALID_MONITOR_SCOPES:
        base['scope'] = raw['scope']
    base['notify_home'] = bool(raw.get('notify_home', True))
    base['notify_email'] = bool(raw.get('notify_email', False))
    return base


def _normalize_config_item(item):
    if not isinstance(item, dict):
        return None
    provider = str(item.get('provider') or 'openai').strip()
    if provider not in PROVIDERS:
        provider = 'openai'
    meta = PROVIDERS[provider]
    cid = str(item.get('id') or '').strip()
    if not cid or len(cid) > 48:
        cid = 'cfg_' + secrets.token_hex(6)
    name = str(item.get('name') or '').strip()[:48] or meta['label']
    base_url = str(item.get('base_url') or meta['base_url']).strip().rstrip('/')
    model = str(item.get('model') or '').strip()[:128]
    protocol = str(item.get('protocol') or meta['default_protocol']).strip()
    if protocol not in VALID_PROTOCOLS:
        protocol = meta['default_protocol']
    reasoning_effort = str(item.get('reasoning_effort') or 'default').strip()
    if reasoning_effort not in VALID_REASONING_LEVELS:
        reasoning_effort = 'default'
    auth_mode = str(item.get('auth_mode') or 'api_key').strip()
    if auth_mode not in VALID_AUTH_MODES:
        auth_mode = 'api_key'
    api_key = str(item.get('api_key') or '').strip()
    oauth_res = {
        'provider': 'chatgpt_subscription',
        'status': 'planned',
        'account_hint': '',
        'expires_at': 0,
    }
    if isinstance(item.get('oauth_reservation'), dict):
        for k in ('provider', 'status', 'account_hint', 'expires_at'):
            if k in item['oauth_reservation']:
                oauth_res[k] = item['oauth_reservation'][k]
    return {
        'id': cid,
        'name': name,
        'provider': provider,
        'base_url': base_url,
        'model': model,
        'protocol': protocol,
        'reasoning_effort': reasoning_effort,
        'auth_mode': auth_mode,
        'api_key': api_key,
        'oauth_reservation': oauth_res,
        'health': _normalize_health(item.get('health')),
    }


def _load_raw_config():
    raw = {}
    try:
        raw = json.loads(get(CONFIG_KEY) or '{}')
    except (TypeError, ValueError):
        raw = {}

    # Migrate legacy v1 {active_provider, profiles} format losslessly
    if isinstance(raw, dict) and 'configs' not in raw and isinstance(raw.get('profiles'), dict):
        configs = []
        active_prov = raw.get('active_provider') if raw.get('active_provider') in PROVIDERS else 'openai'
        active_id = ''
        for pid, p in raw['profiles'].items():
            if pid not in PROVIDERS or not isinstance(p, dict):
                continue
            has_content = bool(p.get('api_key') or p.get('model') or pid == active_prov)
            if not has_content:
                continue
            cid = 'cfg_' + pid
            item = _normalize_config_item({
                **p,
                'id': cid,
                'provider': pid,
                'name': PROVIDERS[pid]['label'] + (f" · {p.get('model')}" if p.get('model') else ''),
            })
            if item:
                configs.append(item)
                if pid == active_prov:
                    active_id = cid
        if not active_id and configs:
            active_id = configs[0]['id']
        return {
            'version': 2,
            'active_id': active_id,
            'configs': configs,
            'monitor': _default_monitor(),
        }

    configs = []
    seen = set()
    for item in (raw.get('configs') if isinstance(raw.get('configs'), list) else []):
        norm = _normalize_config_item(item)
        if norm and norm['id'] not in seen:
            seen.add(norm['id'])
            configs.append(norm)
    active_id = str(raw.get('active_id') or '')
    if active_id not in seen:
        active_id = configs[0]['id'] if configs else ''
    return {
        'version': 2,
        'active_id': active_id,
        'configs': configs,
        'monitor': _normalize_monitor(raw.get('monitor')),
    }


def _save_raw_config(cfg):
    put(CONFIG_KEY, json.dumps(cfg, ensure_ascii=False))


def _find_config(cfg, cid):
    for item in cfg['configs']:
        if item['id'] == cid:
            return item
    return None


def _is_profile_ready(p):
    if not p:
        return False
    return bool(p.get('base_url') and p.get('model') and (p.get('auth_mode') == 'api_key' and p.get('api_key')))


def _mask_key(key):
    if not key:
        return ''
    if len(key) <= 8:
        return '*' * len(key)
    return key[:4] + '…' + key[-4:]


def _public_item(p):
    return {
        'id': p['id'],
        'name': p['name'],
        'provider': p['provider'],
        'base_url': p['base_url'],
        'model': p['model'],
        'protocol': p['protocol'],
        'reasoning_effort': p['reasoning_effort'],
        'auth_mode': p['auth_mode'],
        'has_key': bool(p['api_key']),
        'key_mask': _mask_key(p['api_key']),
        'ready': _is_profile_ready(p),
        'oauth_reservation': p['oauth_reservation'],
        'health': p['health'],
    }


def _public_config(cfg):
    active = _find_config(cfg, cfg['active_id'])
    return {
        'version': 2,
        'active_id': cfg['active_id'],
        'ready': _is_profile_ready(active),
        'configs': [_public_item(p) for p in cfg['configs']],
        'monitor': cfg['monitor'],
        'providers': PROVIDERS,
        'allow_reuse': policy.personal('AI_REUSE'),
    }


def health_summary():
    """Return AI model health summary for the homepage todo center."""
    try:
        cfg = _load_raw_config()
    except Exception:
        return {'total': 0, 'ready': False, 'monitor_enabled': False, 'notify_home': True, 'unhealthy': []}
    active = _find_config(cfg, cfg['active_id'])
    mon = cfg['monitor']
    unhealthy = []
    if mon.get('notify_home', True):
        for p in cfg['configs']:
            h = p['health']
            if h.get('status') == 'error':
                unhealthy.append({
                    'id': p['id'],
                    'name': p['name'],
                    'provider': p['provider'],
                    'model': p['model'],
                    'error': h.get('error') or '连接失败',
                    'last_checked': h.get('last_checked', 0),
                    'fail_count': h.get('fail_count', 1),
                    'is_active': p['id'] == cfg['active_id'],
                })
    return {
        'total': len(cfg['configs']),
        'ready': _is_profile_ready(active),
        'monitor_enabled': bool(mon.get('enabled')),
        'notify_home': bool(mon.get('notify_home', True)),
        'unhealthy': unhealthy,
    }


def _validate_base_url(url):
    u = str(url or '').strip().rstrip('/')
    if not u or len(u) > 256:
        raise ValueError('Base URL 不能为空且长度不超过 256')
    parsed = urlparse(u)
    if parsed.scheme not in ('https', 'http'):
        raise ValueError('Base URL 仅支持 HTTPS 或已授权的本机、内网 HTTP')
    if (parsed.username is not None or not parsed.hostname or parsed.port == 0
            or any(c in u for c in '\\?#') or '%' in parsed.netloc
            or not u.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in u)):
        raise ValueError('Base URL 格式无效')
    local = parsed.hostname in ('localhost', '127.0.0.1', '::1')
    if local:
        if not policy.personal('AI_LOCAL') and u not in os.getenv('OBSERVE_LOCAL_AI_URLS', '').split(','):
            raise ValueError('本机模型地址未获管理员授权')
    elif parsed.hostname.rstrip('.') == 'metadata.google.internal' or (parsed.scheme == 'http' and not (policy.personal('AI_LAN') or os.getenv('OBSERVE_AI_NETWORKS'))):
        raise ValueError('请使用公网 HTTPS 地址')
    else:
        try:
            addr = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            pass
        else:
            if not (policy.lan_address(addr, 'AI') or (parsed.scheme == 'https' and _public_ip(addr))):
                raise ValueError('不允许访问非公网地址')
    return u


def _public_ip(addr):
    addr = getattr(addr, 'ipv4_mapped', None) or addr
    return addr.is_global and not addr.is_multicast and not addr.is_reserved


def _request(url, *, headers, timeout, json=None):
    # Resolve once. The socket uses the selected IP, while TLS and Host use the original name.
    parsed = urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    local = host in ('localhost', '127.0.0.1', '::1')
    try:
        addresses = [ipaddress.ip_address(row[4][0]) for row in
                     socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        public = parsed.scheme == 'https' and all(_public_ip(a) for a in addresses)
        allowed = all(a.is_loopback for a in addresses) if local else (
            public or all(policy.lan_address(a, 'AI') for a in addresses))
        if not addresses or not allowed:
            raise requests.RequestException('禁止访问该地址')
        ip = str(addresses[0])
        proxy = os.getenv('OBSERVE_AI_PROXY') if public and not local else None
        if proxy:
            # CONNECT to the vetted address. TLS and the HTTP Host retain the DNS name.
            manager = urllib3.ProxyManager(proxy, server_hostname=host, assert_hostname=host,
                                           cert_reqs='CERT_REQUIRED')
            pool = manager.connection_from_host(ip, port, scheme='https')
        elif parsed.scheme == 'https':
            pool = urllib3.HTTPSConnectionPool(ip, port, server_hostname=host,
                                               assert_hostname=host, cert_reqs='CERT_REQUIRED')
        else:
            pool = urllib3.HTTPConnectionPool(ip, port)
        req = requests.Request('GET' if json is None else 'POST', url, json=json,
                               headers={**headers, 'Host': parsed.netloc, 'Accept-Encoding': 'gzip' if policy.personal('AI_GZIP') else 'identity'}).prepare()
        with pool:
            raw = pool.urlopen(req.method, req.path_url, body=req.body, headers=dict(req.headers),
                               redirect=False, retries=False, preload_content=False,
                               decode_content=False, timeout=timeout)
            try:
                encoding = raw.headers.get('Content-Encoding', 'identity').lower()
                if 300 <= raw.status < 400 or (encoding != 'identity' and
                        not (encoding == 'gzip' and policy.personal('AI_GZIP'))):
                    raise requests.RequestException('上游重定向或编码不受支持')
                limit = policy.limit('AI_RESPONSE_MIB', 2, 16) * 1024 * 1024
                data = raw.read(limit + 1)
                if len(data) > limit:
                    raise requests.RequestException('上游响应过大')
                if encoding == 'gzip':
                    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    data = decoder.decompress(data, limit + 1)
                    if len(data) > limit or not decoder.eof or decoder.unused_data:
                        raise requests.RequestException('压缩响应无效或过大')
                resp = requests.Response()
                resp.status_code = raw.status
                resp._content = data
                resp.encoding = 'utf-8'
                return resp
            finally:
                raw.close()
    except urllib3.exceptions.TimeoutError as exc:
        raise requests.Timeout() from exc
    except (urllib3.exceptions.HTTPError, OSError, ValueError, UnicodeError, zlib.error) as exc:
        raise requests.RequestException() from exc


def _profile_key(x, saved, provider, base_url):
    key = x.get('api_key') or ''
    if not isinstance(key, str):
        f.abort(400)
    if key.strip() or not saved:
        return key.strip()
    if (provider, base_url) != (saved['provider'], saved['base_url']):
        if (not policy.personal('AI_REUSE') or
                x.get('reuse_for') != [saved['provider'], saved['base_url'], provider, base_url]):
            f.abort(f.make_response(f.jsonify(error='更换供应商或地址时请重新提供 API Key'), 400))
        log('确认复用 AI 密钥 · ' + saved['provider'] + ' → ' + provider + ' ' + urlparse(base_url).netloc)
    return saved['api_key']


def resolve_auth(profile):
    """Resolve upstream auth headers. Reserves chatgpt_oauth for future subscription support."""
    mode = profile.get('auth_mode') or 'api_key'
    if mode == 'chatgpt_oauth':
        raise NotImplementedError('Sign in with ChatGPT（订阅额度认证）将在后续版本开放，当前请先使用 API Key。')
    key = (profile.get('api_key') or '').strip()
    if not key:
        raise ValueError('请先配置模型 API Key')
    return {'Authorization': f'Bearer {key}'}


def config_endpoint():
    with _config_lock:
        return _config_endpoint()


def _config_endpoint():
    if f.request.method == 'GET':
        return _public_config(_load_raw_config())
    x = f.request.json or {}
    op = str(x.get('op') or 'save').strip()
    cfg = _load_raw_config()

    if op == 'activate':
        cid = str(x.get('id') or '').strip()
        target = _find_config(cfg, cid)
        if not target:
            return f.jsonify(error='未找到指定的模型配置'), 404
        cfg['active_id'] = cid
        _save_raw_config(cfg)
        log('切换 AI 模型配置 · ' + target['name'])
        return _public_config(cfg)

    if op == 'delete':
        cid = str(x.get('id') or '').strip()
        target = _find_config(cfg, cid)
        if not target:
            return f.jsonify(error='未找到指定的模型配置'), 404
        cfg['configs'] = [p for p in cfg['configs'] if p['id'] != cid]
        if cfg['active_id'] == cid:
            cfg['active_id'] = cfg['configs'][0]['id'] if cfg['configs'] else ''
        _save_raw_config(cfg)
        log('删除 AI 模型配置 · ' + target['name'])
        return _public_config(cfg)

    if op == 'clear_key':
        cid = str(x.get('id') or '').strip()
        target = _find_config(cfg, cid)
        if not target:
            return f.jsonify(error='未找到指定的模型配置'), 404
        target['api_key'] = ''
        target['health'] = _default_health()
        _save_raw_config(cfg)
        log('清除 AI 密钥 · ' + target['name'])
        return _public_config(cfg)

    if op == 'save_monitor':
        m = x.get('monitor') if isinstance(x.get('monitor'), dict) else x
        schedule_mode = str(m.get('schedule_mode') or 'interval').strip()
        if schedule_mode not in VALID_MONITOR_MODES:
            return f.jsonify(error='不支持的定时检测模式'), 400
        try:
            iv = int(m.get('interval_minutes', 60))
        except (TypeError, ValueError):
            return f.jsonify(error='检测间隔必须为整数分钟'), 400
        if not 5 <= iv <= MAX_INTERVAL_MINUTES:
            return f.jsonify(error=f'检测间隔须在 5–{MAX_INTERVAL_MINUTES} 分钟之间'), 400

        raw_times = m.get('daily_times')
        if not isinstance(raw_times, list):
            raw_times = cfg['monitor']['daily_times']
        clean_times = []
        for t in raw_times:
            ts = str(t or '').strip()
            if not _TIME_RE.fullmatch(ts):
                return f.jsonify(error=f'无效的每日时间点：{ts}（须为 HH:MM）'), 400
            if ts not in clean_times:
                clean_times.append(ts)
        clean_times.sort()
        if schedule_mode == 'daily_time' and not 1 <= len(clean_times) <= 12:
            return f.jsonify(error='每日特定时间模式须设置 1–12 个时间点'), 400

        tz = str(m.get('timezone') or 'Asia/Shanghai').strip()
        try:
            sched_mod.resolve_tz(tz)
        except ValueError as exc:
            return f.jsonify(error=str(exc)), 400

        scope = str(m.get('scope') or 'active').strip()
        if scope not in VALID_MONITOR_SCOPES:
            return f.jsonify(error='不支持的检测范围'), 400

        cfg['monitor'] = {
            'enabled': bool(m.get('enabled', False)),
            'schedule_mode': schedule_mode,
            'interval_minutes': iv,
            'daily_times': clean_times or ['08:00'],
            'timezone': tz,
            'last_slot': cfg['monitor'].get('last_slot', ''),
            'scope': scope,
            'notify_home': bool(m.get('notify_home', True)),
            'notify_email': bool(m.get('notify_email', False)),
        }
        _save_raw_config(cfg)
        log('更新 AI 定时巡检配置')
        return _public_config(cfg)

    if op != 'save':
        return f.jsonify(error='不支持的操作类型'), 400

    provider = str(x.get('provider') or 'openai').strip()
    if provider not in PROVIDERS:
        return f.jsonify(error='未知的模型供应商'), 400

    cid = str(x.get('id') or '').strip()
    existing = _find_config(cfg, cid) if cid else None
    if not existing and len(cfg['configs']) >= MAX_CONFIGS:
        return f.jsonify(error=f'最多保存 {MAX_CONFIGS} 套模型配置'), 400

    try:
        base_url = _validate_base_url(x.get('base_url', existing['base_url'] if existing else PROVIDERS[provider]['base_url']))
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    protocol = str(x.get('protocol') or (existing['protocol'] if existing else PROVIDERS[provider]['default_protocol'])).strip()
    if protocol not in VALID_PROTOCOLS:
        return f.jsonify(error='不支持的接口协议'), 400

    reasoning_effort = str(x.get('reasoning_effort') or (existing['reasoning_effort'] if existing else 'default')).strip()
    if reasoning_effort not in VALID_REASONING_LEVELS:
        return f.jsonify(error='不支持的推理等级'), 400

    auth_mode = str(x.get('auth_mode') or (existing['auth_mode'] if existing else 'api_key')).strip()
    if auth_mode not in VALID_AUTH_MODES:
        return f.jsonify(error='不支持的认证方式'), 400
    if auth_mode == 'chatgpt_oauth' and not PROVIDERS[provider]['supports_chatgpt_oauth']:
        return f.jsonify(error='仅 OpenAI 兼容预设支持预留 ChatGPT 订阅认证'), 400

    model = str(x.get('model', existing['model'] if existing else '')).strip()
    if len(model) > 128:
        return f.jsonify(error='模型名称过长'), 400

    raw_name = str(x.get('name') or '').strip()
    name = raw_name[:48] if raw_name else (f"{PROVIDERS[provider]['label']} · {model}" if model else PROVIDERS[provider]['label'])

    new_key = str(x.get('api_key') or '').strip()
    api_key = _profile_key(x, existing, provider, base_url)

    if existing:
        conn_changed = (
            existing['provider'] != provider
            or existing['base_url'] != base_url
            or existing['model'] != model
            or existing['protocol'] != protocol
            or existing['auth_mode'] != auth_mode
            or bool(new_key)
        )
        existing['name'] = name
        existing['provider'] = provider
        existing['base_url'] = base_url
        existing['model'] = model
        existing['protocol'] = protocol
        existing['reasoning_effort'] = reasoning_effort
        existing['auth_mode'] = auth_mode
        existing['api_key'] = api_key
        if conn_changed:
            existing['health'] = _default_health()
        saved_id = existing['id']
    else:
        saved_id = 'cfg_' + secrets.token_hex(6)
        cfg['configs'].append({
            'id': saved_id,
            'name': name,
            'provider': provider,
            'base_url': base_url,
            'model': model,
            'protocol': protocol,
            'reasoning_effort': reasoning_effort,
            'auth_mode': auth_mode,
            'api_key': api_key,
            'oauth_reservation': {
                'provider': 'chatgpt_subscription',
                'status': 'planned',
                'account_hint': '',
                'expires_at': 0,
            },
            'health': _default_health(),
        })

    if x.get('set_active', False) or not cfg['active_id']:
        cfg['active_id'] = saved_id

    _save_raw_config(cfg)
    log('保存 AI 模型配置 · ' + name)
    out = _public_config(cfg)
    out['saved_id'] = saved_id
    return out


def models_endpoint():
    x = f.request.json or {}
    cfg = _load_raw_config()
    cid = str(x.get('id') or '').strip()
    saved = _find_config(cfg, cid) if cid else None
    provider = str(x.get('provider') or (saved['provider'] if saved else 'openai')).strip()
    if provider not in PROVIDERS:
        return f.jsonify(error='未知的模型供应商'), 400
    try:
        base_url = _validate_base_url(x.get('base_url') or (saved['base_url'] if saved else PROVIDERS[provider]['base_url']))
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    temp_profile = dict(saved) if saved else {'auth_mode': 'api_key', 'api_key': ''}
    temp_profile['api_key'] = _profile_key(x, saved, provider, base_url)
    if isinstance(x.get('auth_mode'), str) and x['auth_mode'].strip():
        temp_profile['auth_mode'] = x['auth_mode'].strip()

    try:
        headers = resolve_auth(temp_profile)
    except NotImplementedError as exc:
        return f.jsonify(error=str(exc)), 501
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    url = base_url + '/models'
    try:
        resp = _request(url, headers=headers, timeout=20)
    except requests.RequestException as exc:
        return f.jsonify(error=f'连接模型接口失败：{exc.__class__.__name__}'), 502

    if resp.status_code == 401:
        return f.jsonify(error='API Key 无效或未授权（401）'), 400
    if not resp.ok:
        return f.jsonify(error=f'获取模型列表失败（HTTP {resp.status_code}）'), 502

    try:
        body = resp.json()
    except ValueError:
        return f.jsonify(error='模型列表响应不是有效的 JSON'), 502

    items = body.get('data') if isinstance(body, dict) else (body if isinstance(body, list) else [])
    raw_ids = []
    for item in items:
        mid = item.get('id') if isinstance(item, dict) else (item if isinstance(item, str) else '')
        if isinstance(mid, str) and mid.strip():
            raw_ids.append(mid.strip())

    unique_ids = sorted(set(raw_ids))
    filtered = [m for m in unique_ids if is_chat_model(m)]
    return {
        'models': filtered,
        'total': len(unique_ids),
        'excluded': len(unique_ids) - len(filtered),
    }


def test_profile_connection(profile):
    """Actively probe the configured model and protocol with a tiny request. Returns (ok, ms, error)."""
    model = (profile.get('model') or '').strip()
    if not model:
        return False, 0, '未填写模型名称'
    try:
        base_url = _validate_base_url(profile.get('base_url'))
        headers = resolve_auth(profile)
    except NotImplementedError as exc:
        return False, 0, str(exc)
    except ValueError as exc:
        return False, 0, str(exc)

    headers['Content-Type'] = 'application/json'
    provider = profile.get('provider') or 'openai'
    protocol = profile.get('protocol') or 'chat'

    if protocol == 'responses':
        url = base_url + '/responses'
        payload = {
            'model': model,
            'input': 'Reply with OK.',
            'max_output_tokens': 32,
        }
    else:
        url = base_url + '/chat/completions'
        payload = {
            'model': model,
            'messages': [{'role': 'user', 'content': 'Reply with OK.'}],
            'max_tokens': 32,
        }
        if provider == 'mimo':
            payload['thinking'] = {'type': 'disabled'}
        elif provider == 'deepseek' and 'reasoner' not in model.lower():
            payload['thinking'] = {'type': 'disabled'}

    t0 = time.monotonic()
    try:
        resp = _request(url, headers=headers, json=payload, timeout=TEST_TIMEOUT)
    except requests.Timeout:
        return False, int((time.monotonic() - t0) * 1000), f'连接超时（>{TEST_TIMEOUT}s）'
    except requests.RequestException as exc:
        return False, int((time.monotonic() - t0) * 1000), f'网络请求失败：{exc.__class__.__name__}'
    ms = int((time.monotonic() - t0) * 1000)

    if not resp.ok:
        detail = ''
        try:
            err_body = resp.json()
            if isinstance(err_body, dict):
                e = err_body.get('error')
                detail = e.get('message', '') if isinstance(e, dict) else str(e or '')
        except ValueError:
            detail = resp.text[:160]
        hint = '（可能不支持 Responses API）' if resp.status_code == 404 and protocol == 'responses' else ''
        msg = f'HTTP {resp.status_code}{hint}' + (f'：{detail[:180]}' if detail else '')
        return False, ms, msg

    try:
        body = resp.json()
        if protocol == 'responses':
            if not isinstance(body, dict) or ('output' not in body and 'output_text' not in body and 'id' not in body):
                return False, ms, 'Responses API 返回格式异常'
        else:
            if not isinstance(body, dict) or not body.get('choices'):
                return False, ms, 'Chat Completions 未返回 choices'
    except ValueError:
        return False, ms, '上游响应不是有效 JSON'

    return True, ms, ''


def _send_ai_alert_email(subject, body_text):
    try:
        m = json.loads(sec_mod.credentials('mail'))
        msg = EmailMessage()
        msg['Subject'] = subject
        msg['From'] = m['sender']
        msg['To'] = m['recipients'][0]
        msg.set_content(body_text)
        sec_mod.send_mail(m, msg)
        return True
    except Exception as exc:
        _app_ref.logger.warning('AI alert email: %s', type(exc).__name__)
        return False


def _record_health_result(item, ok, ms, err_msg, now_ts, notify_email=False):
    h = item['health']
    prev_alerted = bool(h.get('alerted', False))
    h['last_checked'] = int(now_ts)
    h['ms'] = int(ms)
    if ok:
        h['status'] = 'ok'
        h['error'] = ''
        h['fail_count'] = 0
        if prev_alerted:
            h['alerted'] = False
            log(f"AI 模型已恢复 · {item['name']} ({ms} ms)")
            if notify_email:
                return (
                    f"[Observe] AI 模型已恢复：{item['name']}",
                    f"模型配置「{item['name']}」（{item['model']}）连接检测已恢复正常，耗时 {ms} ms。\n",
                )
    else:
        h['status'] = 'error'
        h['error'] = str(err_msg or '连接失败')[:300]
        h['fail_count'] = int(h.get('fail_count') or 0) + 1
        if not prev_alerted:
            h['alerted'] = True
            log(f"AI 模型不可用 · {item['name']} · {h['error'][:120]}")
            if notify_email:
                return (
                    f"[Observe] AI 模型不可用告警：{item['name']}",
                    f"模型配置「{item['name']}」（供应商：{item['provider']}，模型：{item['model']}）检测失败。\n"
                    f"失败原因：{h['error']}\n请登录 Observe 偏好设置页面核查 API Key、额度或网络连通性。\n",
                )


def _merge_health(snapshot, ok, ms, error, ts, notify=False):
    # The network call runs outside this section. Drop stale results after edits or deletion.
    with _config_lock:
        current = _load_raw_config()
        item = _find_config(current, snapshot['id'])
        if item != snapshot:
            return current
        mail = _record_health_result(item, ok, ms, error, ts, notify and current['monitor']['notify_email'])
        _save_raw_config(current)
    if mail:
        _send_ai_alert_email(*mail)
    return current


def run_scheduled_checks(force=False, now_ts=None):
    """Run scheduled (or forced) AI connection checks. Safe to invoke from worker or tests."""
    if not _check_lock.acquire(blocking=False):
        if force and f.has_request_context():
            f.abort(409)
        return []
    try:
        ts = int(time.time() if now_ts is None else now_ts)
        cfg = _load_raw_config()
        mon = cfg['monitor']
        if not force and not mon.get('enabled'):
            return []

        if mon.get('scope') == 'all':
            targets = [p for p in cfg['configs'] if _is_profile_ready(p)]
        else:
            active = _find_config(cfg, cfg['active_id'])
            targets = [active] if _is_profile_ready(active) else []

        if not targets:
            return []

        due_targets = []
        slot_to_mark = ''
        if force:
            due_targets = targets
        elif mon.get('schedule_mode') == 'daily_time':
            tz = sched_mod.resolve_tz(mon.get('timezone') or 'Asia/Shanghai')
            dt = datetime.fromtimestamp(ts, tz=tz)
            hm = dt.strftime('%H:%M')
            slot = dt.strftime('%Y-%m-%d %H:%M')
            if hm in (mon.get('daily_times') or []) and mon.get('last_slot') != slot:
                due_targets = targets
                slot_to_mark = slot
        else:
            interval_sec = max(5, int(mon.get('interval_minutes', 60))) * 60
            for p in targets:
                if ts - int(p['health'].get('last_checked') or 0) >= interval_sec:
                    due_targets.append(p)

        if not due_targets:
            return []

        results = []
        notify_email = bool(mon.get('notify_email', False))
        for p in due_targets:
            try:
                ok, ms, err_msg = test_profile_connection(p)
            except Exception as exc:
                _app_ref.logger.error('AI probe: %s', type(exc).__name__)
                ok, ms, err_msg = False, 0, '检测失败'
            _merge_health(p, ok, ms, err_msg, ts, notify_email)
            results.append({'id': p['id'], 'name': p['name'], 'ok': ok, 'ms': ms, 'error': err_msg})

        if slot_to_mark:
            with _config_lock:
                current = _load_raw_config()
                if current['monitor'] == mon:
                    current['monitor']['last_slot'] = slot_to_mark
                    _save_raw_config(current)
        return results
    finally:
        _check_lock.release()


def _monitor_worker(app):
    while True:
        time.sleep(30)
        try:
            with app.app_context():
                run_scheduled_checks(force=False)
        except Exception as exc:
            app.logger.error('AI monitor: %s', type(exc).__name__)


def test_endpoint():
    x = f.request.json or {}
    if x.get('op') == 'run_all':
        results = run_scheduled_checks(force=True)
        cfg = _load_raw_config()
        return {'results': results, 'config': _public_config(cfg)}

    cfg = _load_raw_config()
    cid = str(x.get('id') or '').strip()
    saved = _find_config(cfg, cid) if cid else None

    if saved and not any(k in x for k in ('base_url', 'model', 'protocol', 'api_key', 'provider')):
        # Direct test of a saved profile
        ok, ms, err_msg = test_profile_connection(saved)
        ts = int(time.time())
        cfg = _merge_health(saved, ok, ms, err_msg, ts)
        return {
            'ok': ok,
            'ms': ms,
            'error': err_msg,
            'checked_at': ts,
            'config': _public_config(cfg),
        }

    # Ad-hoc form test (before saving)
    provider = str(x.get('provider') or (saved['provider'] if saved else 'openai')).strip()
    if provider not in PROVIDERS:
        return f.jsonify(error='未知的模型供应商'), 400
    try:
        base_url = _validate_base_url(x.get('base_url') or (saved['base_url'] if saved else PROVIDERS[provider]['base_url']))
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400
    temp = {
        'provider': provider,
        'base_url': base_url,
        'model': x.get('model') if 'model' in x else (saved['model'] if saved else ''),
        'protocol': x.get('protocol') or (saved['protocol'] if saved else PROVIDERS[provider]['default_protocol']),
        'auth_mode': x.get('auth_mode') or (saved['auth_mode'] if saved else 'api_key'),
        'api_key': _profile_key(x, saved, provider, base_url),
    }
    ok, ms, err_msg = test_profile_connection(temp)
    ts = int(time.time())

    # If testing an existing saved profile whose connection params match, persist health
    if saved and not str(x.get('api_key') or '').strip() and (
        temp['provider'] == saved['provider']
        and str(temp['base_url']).rstrip('/') == saved['base_url']
        and str(temp['model']).strip() == saved['model']
        and temp['protocol'] == saved['protocol']
    ):
        cfg = _merge_health(saved, ok, ms, err_msg, ts)
        return {'ok': ok, 'ms': ms, 'error': err_msg, 'checked_at': ts, 'config': _public_config(cfg)}

    return {'ok': ok, 'ms': ms, 'error': err_msg, 'checked_at': ts}


def build_chat_payload(provider, model, reasoning_effort, system_prompt, user_messages):
    """Build OpenAI Chat Completions payload with DeepSeek and MiMo reasoning adaptations."""
    clean_messages = [{'role': 'system', 'content': system_prompt}]
    for m in user_messages:
        role = m.get('role')
        if role not in ('user', 'assistant'):
            continue
        # DeepSeek strictly rejects historical reasoning_content in multi-turn messages (HTTP 400).
        content = str(m.get('content') or '')
        if content:
            clean_messages.append({'role': role, 'content': content})

    payload = {
        'model': model,
        'messages': clean_messages,
        'response_format': {'type': 'json_object'},
    }

    effort = (reasoning_effort or 'default').strip()
    is_legacy_ds_reasoner = provider == 'deepseek' and 'reasoner' in model.lower()

    if provider == 'deepseek':
        if effort == 'none':
            if not is_legacy_ds_reasoner:
                payload['thinking'] = {'type': 'disabled'}
                payload['reasoning_effort'] = 'none'
        elif effort != 'default':
            mapped = {'minimal': 'low', 'medium': 'high', 'xhigh': 'high'}.get(effort, effort)
            if mapped in ('low', 'high', 'max'):
                if not is_legacy_ds_reasoner:
                    payload['thinking'] = {'type': 'enabled'}
                    payload['reasoning_effort'] = mapped
    elif provider == 'mimo':
        if effort == 'none':
            payload['thinking'] = {'type': 'disabled'}
        elif effort != 'default':
            payload['thinking'] = {'type': 'enabled'}
            mapped = {'minimal': 'low', 'xhigh': 'high', 'max': 'high'}.get(effort, effort)
            if mapped in ('low', 'medium', 'high'):
                payload['reasoning_effort'] = mapped
    else:
        if effort != 'default':
            mapped = 'high' if effort == 'max' else effort
            payload['reasoning_effort'] = mapped

    return payload


def build_responses_payload(provider, model, reasoning_effort, system_prompt, user_messages):
    """Build OpenAI Responses API (/responses) payload with reasoning and JSON output format."""
    input_items = []
    for m in user_messages:
        role = m.get('role')
        if role not in ('user', 'assistant'):
            continue
        content = str(m.get('content') or '')
        if content:
            input_items.append({'role': role, 'content': content})

    payload = {
        'model': model,
        'instructions': system_prompt,
        'input': input_items,
        'text': {'format': {'type': 'json_object'}},
    }

    effort = (reasoning_effort or 'default').strip()
    if effort != 'default':
        if provider == 'mimo':
            mapped = {'minimal': 'low', 'xhigh': 'high', 'max': 'high'}.get(effort, effort)
            payload['reasoning'] = {'effort': mapped}
        elif provider == 'deepseek':
            mapped = {'minimal': 'low', 'medium': 'high', 'xhigh': 'high'}.get(effort, effort)
            payload['reasoning'] = {'effort': mapped}
        else:
            mapped = 'high' if effort == 'max' else effort
            reasoning_obj = {'effort': mapped}
            if mapped != 'none':
                reasoning_obj['summary'] = 'auto'
            payload['reasoning'] = reasoning_obj
    elif provider == 'openai':
        payload['reasoning'] = {'summary': 'auto'}

    return payload


def _split_think_tags(text):
    if not isinstance(text, str):
        return '', ''
    parts = _THINK_TAG_RE.findall(text)
    if not parts:
        return text, ''
    cleaned = _THINK_TAG_RE.sub('', text).strip()
    return cleaned, '\n\n'.join(p.strip() for p in parts if p.strip())


def parse_chat_response(body):
    choices = body.get('choices') if isinstance(body, dict) else None
    if not choices or not isinstance(choices, list):
        raise ValueError('模型未返回有效 choices')
    msg = choices[0].get('message') or {}
    raw_content = msg.get('content') or ''
    if isinstance(raw_content, list):
        raw_content = ''.join(
            part.get('text', '') if isinstance(part, dict) else str(part)
            for part in raw_content
        )
    content, inline_think = _split_think_tags(str(raw_content))
    reasoning = msg.get('reasoning_content') or msg.get('reasoning') or ''
    if isinstance(reasoning, list):
        reasoning = '\n'.join(
            item.get('text', '') if isinstance(item, dict) else str(item)
            for item in reasoning
        )
    reasoning = str(reasoning).strip()
    if inline_think:
        reasoning = (reasoning + '\n\n' + inline_think).strip() if reasoning else inline_think
    usage = body.get('usage') if isinstance(body.get('usage'), dict) else {}
    return content, reasoning, usage


def parse_responses_response(body):
    if not isinstance(body, dict):
        raise ValueError('Responses API 响应格式无效')
    reasoning_parts = []
    text_parts = []
    output = body.get('output')
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            itype = item.get('type')
            if itype == 'reasoning':
                for key in ('summary', 'content'):
                    blocks = item.get(key)
                    if isinstance(blocks, list):
                        for b in blocks:
                            if isinstance(b, dict) and b.get('text'):
                                reasoning_parts.append(str(b['text']))
                            elif isinstance(b, str) and b.strip():
                                reasoning_parts.append(b.strip())
                    elif isinstance(blocks, str) and blocks.strip():
                        reasoning_parts.append(blocks.strip())
            elif itype == 'message':
                blocks = item.get('content')
                if isinstance(blocks, list):
                    for b in blocks:
                        if isinstance(b, dict) and b.get('type') in ('output_text', 'text') and b.get('text'):
                            text_parts.append(str(b['text']))
    raw_content = ''.join(text_parts).strip() or str(body.get('output_text') or '').strip()
    content, inline_think = _split_think_tags(raw_content)
    reasoning = '\n\n'.join(p.strip() for p in reasoning_parts if p.strip())
    if inline_think:
        reasoning = (reasoning + '\n\n' + inline_think).strip() if reasoning else inline_think
    usage = body.get('usage') if isinstance(body.get('usage'), dict) else {}
    return content, reasoning, usage


def extract_json_object(text):
    raw = str(text or '').strip()
    if not raw:
        raise ValueError('模型输出为空')
    fence = re.search(r'```(?:json)?\s*([\s\S]*?)```', raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    start = raw.find('{')
    end = raw.rfind('}')
    if start >= 0 and end > start:
        obj = json.loads(raw[start:end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError('模型未返回有效的 JSON 对象')


def _safe_snapshot():
    try:
        return data_fn()
    except Exception:
        return {'data': {}, 'links': {}, 'limits': {}}


def _scene_prompt_and_context(scene, ctx):
    p = int(ctx.get('p') or 1)
    if scene == 'device_schedule':
        dev_name = str(ctx.get('device_name') or '目标设备')
        tz = str(ctx.get('timezone') or 'Asia/Shanghai')
        return (
            '你是 Observe 运维平台的「设备开关机与告警静默策略」配置助手。\n'
            f'当前设备：{dev_name}，当前默认时区：{tz}。\n'
            '请严格输出 JSON 对象：{"summary": "一句话中文说明生成了什么策略", "draft": { ... }}。\n'
            'draft 必须符合以下结构：\n'
            '{\n'
            '  "mode": "always_on" | "scheduled" | "on_demand",\n'
            '  "timezone": "IANA 时区，如 Asia/Shanghai",\n'
            '  "windows": [{"days": [1..7], "start": "HH:MM", "end": "HH:MM", "label": "简短备注(<=48字)"}],\n'
            '  "grace_before": 0..180 整数分钟,\n'
            '  "grace_after": 0..180 整数分钟,\n'
            '  "window_action": "skip" | "probe",\n'
            '  "probe_interval": 60..86400 整数秒,\n'
            '  "clear_active_on_window": boolean,\n'
            '  "suppress": {"offline": bool, "heartbeat": bool, "ddns": bool, "links": bool, "home_todo": bool}\n'
            '}\n'
            '注意：days 中 1=周一..7=周日；end < start 表示跨午夜延续到次日（例如周二凌晨2点属于周一23:00-07:00，days应包含1）；start==end 表示全天关机。'
        )

    if scene == 'device_limits':
        snap = _safe_snapshot()
        global_limits = snap.get('limits') or {}
        return (
            '你是 Observe 运维平台的「单设备独立告警阈值」配置助手。\n'
            f'当前全局默认阈值参考：{json.dumps(global_limits, ensure_ascii=False)}。\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 为仅包含需要覆盖的字段对象（未提及的字段不要包含或设为 null，表示继承全局）：\n'
            '允许字段：busy(CPU % 1-100), ram(内存 % 1-100), disk(卷占用 % 1-100), hot(热区温度 °C 20-130), '
            'drive(硬盘温度 °C 20-100), loss(丢包 % 1-100), latency(延迟 ms 1-10000), quota(发送 GB), '
            'offline_checks(连续离线次数 1-100), high_checks(连续超限次数 1-100)。'
        )

    if scene == 'workflow':
        nodes = ex_mod.rows('select id,name,kind,enabled from nodes')
        subs = events_mod.rows('select id,repo,topics,enabled from subscriptions where p=?', p)
        clients = rows('select id,name from clients where p=?', p)
        return (
            '你是 Observe 运维平台的「工作流编排」配置助手。\n'
            f'当前项目 #{p} 可用节点：{json.dumps(nodes, ensure_ascii=False)}\n'
            f'可用 GitHub 订阅：{json.dumps(subs, ensure_ascii=False)}\n'
            f'可用应用：{json.dumps(clients, ensure_ascii=False)}\n'
            f'节点检查可用 action 及字段下标(field)：{json.dumps(ex_mod.ACTIONS, ensure_ascii=False)}\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": {"name": "工作流名称", "config": { ... }}}。\n'
            'config 结构：\n'
            '{\n'
            '  "mode": "manual" | "timer" | "event",\n'
            '  "minutes": 1..43200 (timer 模式),\n'
            '  "sub": 订阅ID或"" (event 模式),\n'
            '  "topic": "如 release / push" (event 模式),\n'
            '  "steps": [\n'
            '    // {"kind":"check","node":"节点id","action":"system|load|memory|disk|traffic","field":0}\n'
            '    // {"kind":"python","expr":"含变量x的四则/取模表达式，如 x / 1024"}\n'
            '    // {"kind":"condition","op":"gt|lt|eq|ge|le","limit":数字,"otherwise":-1表示失败结束|0表示正常结束|或目标步骤1-based序号(须>=当前步骤序号+2)}\n'
            '    // {"kind":"http","target":"heartbeat|console"}\n'
            '    // {"kind":"approval","text":"审批提示"}\n'
            '    // {"kind":"release","text":"测试版本标记"}\n'
            '    // {"kind":"notify","text":"通知内容，可用 {x} 引用当前数值"}\n'
            '    // {"kind":"script","source":"沙箱Python代码，给result赋值"}\n'
            '    // {"kind":"deploy","source":"沙箱Python代码","probe":3,"expected":6} (其前一步必须是 approval)\n'
            '  ],\n'
            '  "grants": {"trigger": ["check:ecs:disk", "notify", ...], "app:<id>": [...]}\n'
            '}\n'
            '注意：release/deploy 整个流程最多 1 个；若为自动/定时/事件触发，请把所有步骤所需能力自动加入 grants["trigger"]。'
        )

    if scene == 'api_route':
        snap = _safe_snapshot()
        clients = rows('select id,name from clients where p=?', p)
        devs = {k: v.get('name', k) for k, v in (snap.get('data') or {}).items()}
        links = {k: v.get('name', k) for k, v in (snap.get('links') or {}).items()}
        return (
            '你是 Observe 运维平台的「自定义只读查询接口」配置助手。\n'
            f'当前项目 #{p} 应用列表：{json.dumps(clients, ensure_ascii=False)}\n'
            f'设备列表：{json.dumps(devs, ensure_ascii=False)}\n'
            f'链路列表：{json.dumps(links, ensure_ascii=False)}\n'
            f'可选数据源及字段：{json.dumps(ep_mod.FIELDS, ensure_ascii=False)}\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 结构：\n'
            '{\n'
            '  "slug": "小写字母开头的路径名，仅含 a-z0-9-，长度<=48",\n'
            '  "source": "devices" | "links" | "summary",\n'
            '  "fields": ["合法字段名..."],\n'
            '  "clients": [应用ID整数...],\n'
            '  "rpm": 1..600 整数,\n'
            '  "active": false,\n'
            '  "options": {"aliases": {"原字段":"英文别名"}, "anonymous": false, "ids": ["公开资源ID"]}\n'
            '}'
        )

    if scene == 'mcp_instance':
        clients = rows('select id,name from clients where p=?', p)
        tools = {k: v['description'] for k, v in mcp_mod.TOOLS.items()}
        return (
            '你是 Observe 运维平台的「MCP 工具实例与权限矩阵」配置助手。\n'
            f'当前项目 #{p} 应用列表：{json.dumps(clients, ensure_ascii=False)}\n'
            f'可用 MCP 工具：{json.dumps(tools, ensure_ascii=False)}\n'
            '其中只读工具为 devices/links/tables/rows/files/compute/workflows/status，写入/执行工具为 insert/run。\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 结构：\n'
            '{\n'
            '  "slug": "小写字母开头，仅含 a-z0-9-，长度<=24",\n'
            '  "rpm": 1..600 整数,\n'
            '  "enabled": true,\n'
            '  "methods": ["key" | "oauth" | "hmac"],\n'
            '  "grants": {"<应用ID字符串>": ["工具名..."]}\n'
            '}'
        )

    if scene == 'business_table':
        return (
            '你是 Observe 运维平台的「可视化业务数据表建表」配置助手。\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 结构：\n'
            '{\n'
            '  "name": "表名（小写字母开头，仅含 a-z0-9_，长度<=40）",\n'
            '  "cols": [{"name": "字段名(小写字母/数字/下划线)", "type": "text" | "number" | "bool"}]\n'
            '}'
        )

    if scene == 'business_bucket':
        return (
            '你是 Observe 运维平台的「应用文件存储策略」配置助手。\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 结构：\n'
            '{\n'
            '  "enabled": true,\n'
            '  "primary": "ecs" | "nas" | "s3",\n'
            '  "mode": "stage" | "fallback" | "reject",\n'
            '  "replica": "" | "ecs" | "nas" | "s3",\n'
            '  "fallback": "ecs" | "nas" | "s3",\n'
            '  "quota": 配额MiB整数(1..1048576),\n'
            '  "stage": 暂存上限MiB整数(1..65536),\n'
            '  "days": 保留天数整数(0..3650),\n'
            '  "cache": 0..65536 整数\n'
            '}'
        )

    if scene == 'execution_job':
        nodes = ex_mod.rows('select id,name,kind,enabled,healthy,seen,token is not null as issued from nodes')
        return (
            '你是 Observe 运维平台的「执行中心只读巡检任务」配置助手。\n'
            f'可用执行节点：{json.dumps(nodes, ensure_ascii=False)}\n'
            f'预设只读动作：{json.dumps(ex_mod.ACTIONS, ensure_ascii=False)}\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": { ... }}。\n'
            'draft 结构：\n'
            '{\n'
            '  "nodes": ["节点id..."],\n'
            '  "action": "system" | "load" | "memory" | "disk" | "traffic",\n'
            '  "samples": 1..10 整数,\n'
            '  "gap": 1..30 整数秒,\n'
            '  "timeout": 5..300 整数秒 (必须严格大于 (samples - 1) * gap),\n'
            '  "parallel": 1..4 整数,\n'
            '  "retries": 0..3 整数\n'
            '}'
        )

    if scene == 'deploy_env':
        return (
            '你是 Observe 运维平台的「部署 .env 配置文件」生成助手。\n'
            '请严格输出 JSON 对象：{"summary": "一句话说明", "draft": {"entries": [{"key": "OBSERVE_...", "value": "...", "comment": "简短中文注释"}]}}。\n'
            '规则：\n'
            '1. 仅使用合法的 Observe 环境变量。\n'
            '2. OBSERVE_SSH_TARGETS / OBSERVE_DDNS_RECORDS / OBSERVE_LINKS 的 value 必须是严格合法的单行紧凑 JSON 字符串。\n'
            '3. 不包含换行符或引号包裹的非法格式。'
        )

    raise ValueError('不支持的配置场景：' + str(scene))


def _clamp_int(val, lo, hi, default):
    try:
        if isinstance(val, bool):
            return default
        n = int(round(float(val)))
        return max(lo, min(hi, n))
    except (TypeError, ValueError):
        return default


def validate_scene_draft(scene, raw_draft, ctx):
    """Validate and sanitize AI-generated draft against strict Observe module rules."""
    if not isinstance(raw_draft, dict):
        raise ValueError('AI 返回的 draft 格式不是对象')
    p = int(ctx.get('p') or 1)
    warnings = []

    if scene == 'device_schedule':
        cleaned = sched_mod.validate_schedule(raw_draft)
        if cleaned['mode'] == 'scheduled' and cleaned['window_action'] == 'skip':
            warnings.append('窗口内将跳过 SSH 采集（不产生失败样本）；若需提前开机感知或持续证书探测，可改为「降频探测」。')
        if cleaned['clear_active_on_window']:
            warnings.append('已开启「进入窗口时自动静默此前已触发的离线告警」，请确认是否符合预期。')
        return cleaned, warnings

    if scene == 'device_limits':
        cleaned = {}
        for k, (lo, hi) in LIMIT_FIELDS.items():
            v = raw_draft.get(k)
            if v is None or v == '':
                continue
            try:
                num = int(round(float(v))) if k in ('offline_checks', 'high_checks') else round(float(v), 1)
                if math.isfinite(num) and lo <= num <= hi:
                    cleaned[k] = num
            except (TypeError, ValueError):
                continue
        if not cleaned:
            warnings.append('未检测到需要覆盖的独立阈值，将全部继承全局默认阈值。')
        return cleaned, warnings

    if scene == 'workflow':
        name = str(raw_draft.get('name') or 'AI 生成工作流').strip()[:48]
        cfg = raw_draft.get('config') if isinstance(raw_draft.get('config'), dict) else raw_draft
        mode = cfg.get('mode') if cfg.get('mode') in ('manual', 'timer', 'event') else 'manual'
        minutes = _clamp_int(cfg.get('minutes'), 1, 43200, 60)
        sub = cfg.get('sub', '')
        topic = str(cfg.get('topic') or 'release').strip()
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,60}', topic):
            topic = 'release'

        valid_nodes = {r['id'] for r in ex_mod.rows('select id from nodes')}
        default_node = 'ecs' if 'ecs' in valid_nodes else (next(iter(valid_nodes), 'ecs'))
        raw_steps = cfg.get('steps') if isinstance(cfg.get('steps'), list) else []
        steps = []
        for s in raw_steps[:30]:
            if not isinstance(s, dict):
                continue
            kind = s.get('kind')
            if kind == 'check':
                node = str(s.get('node') or default_node)
                if node not in valid_nodes:
                    node = default_node
                action = s.get('action') if s.get('action') in ex_mod.READ_ONLY else 'system'
                field = _clamp_int(s.get('field'), 0, len(ex_mod.ACTIONS[action]) - 1, 0)
                steps.append({'kind': 'check', 'node': node, 'action': action, 'field': field})
            elif kind == 'http':
                target = s.get('target') if s.get('target') in flows_mod.TARGETS else 'heartbeat'
                steps.append({'kind': 'http', 'target': target})
            elif kind == 'python':
                expr = str(s.get('expr') or 'x').strip()[:160]
                flows_mod.calc(expr, 0, True)
                steps.append({'kind': 'python', 'expr': expr})
            elif kind == 'condition':
                op = s.get('op') if s.get('op') in flows_mod.COMPARE else 'gt'
                limit = float(s.get('limit', 0))
                if not math.isfinite(limit):
                    limit = 0.0
                otherwise = _clamp_int(s.get('otherwise'), -1, 30, -1)
                steps.append({'kind': 'condition', 'op': op, 'limit': limit, 'otherwise': otherwise})
            elif kind in ('notify', 'approval', 'release'):
                text = str(s.get('text') or '流程通知：{x}').strip()[:160]
                steps.append({'kind': kind, 'text': text or '流程通知'})
            elif kind == 'script':
                source = str(s.get('source') or 'result = x')
                steps.append({'kind': 'script', 'source': source})
                warnings.append('工作流包含沙箱 Python 脚本步骤，请仔细核对代码逻辑后再启用。')
            elif kind == 'deploy':
                source = str(s.get('source') or 'result = x')
                probe = float(s.get('probe', 1))
                expected = float(s.get('expected', 1))
                if not steps or steps[-1]['kind'] != 'approval':
                    steps.append({'kind': 'approval', 'text': '确认发布计算服务'})
                steps.append({'kind': 'deploy', 'source': source, 'probe': probe, 'expected': expected})
                warnings.append('工作流包含发布计算服务步骤，已确保前置于人工审批，请谨慎核对。')

        if not steps:
            raise ValueError('AI 未能生成有效的工作流步骤')

        for idx, st in enumerate(steps):
            if st['kind'] == 'condition':
                ow = st['otherwise']
                if ow not in (-1, 0) and not (idx + 2 <= ow <= len(steps)):
                    st['otherwise'] = -1

        caps = [flows_mod.cap(s) for s in steps]
        cap_set = set(caps)
        valid_clients = {f"app:{r['id']}" for r in rows('select id from clients where p=?', p)}
        raw_grants = cfg.get('grants') if isinstance(cfg.get('grants'), dict) else {}
        grants = {}
        for actor, allowed in raw_grants.items():
            if actor == 'trigger' or actor in valid_clients:
                if isinstance(allowed, list):
                    grants[actor] = [c for c in dict.fromkeys(allowed) if c in cap_set]
        if mode in ('timer', 'event') and not grants.get('trigger'):
            grants['trigger'] = list(dict.fromkeys(caps))

        if mode == 'event':
            valid_subs = {str(r['id']) for r in events_mod.rows('select id from subscriptions where p=?', p)}
            sub_id = str(sub or '').strip()
            if sub_id not in valid_subs:
                if valid_subs:
                    sub = next(iter(valid_subs))
                else:
                    mode = 'manual'
                    sub = ''
                    warnings.append('当前项目尚未配置 GitHub 订阅，触发模式已暂设为「手动 / API」。')
            else:
                sub = sub_id

        out_cfg = {'mode': mode, 'minutes': minutes, 'sub': sub, 'topic': topic, 'steps': steps, 'grants': grants}
        flows_mod.validate(p, out_cfg)
        return {'name': name, 'config': out_cfg}, warnings

    if scene == 'api_route':
        slug = re.sub(r'[^a-z0-9-]', '-', str(raw_draft.get('slug') or 'custom-api').lower()).strip('-')[:48]
        if not slug or not slug[0].isalpha():
            slug = 'api-' + (slug or 'query')[:44]
        source = raw_draft.get('source') if raw_draft.get('source') in ep_mod.FIELDS else 'devices'
        allowed_fields = ep_mod.FIELDS[source]
        fields = [k for k in (raw_draft.get('fields') or []) if k in allowed_fields]
        fields = list(dict.fromkeys(fields)) or allowed_fields[:2]

        valid_clients = {r['id'] for r in rows('select id from clients where p=?', p)}
        clients = []
        for cid in (raw_draft.get('clients') or []):
            try:
                ic = int(cid)
                if ic in valid_clients and ic not in clients:
                    clients.append(ic)
            except (TypeError, ValueError):
                pass
        rpm = _clamp_int(raw_draft.get('rpm'), 1, 600, 60)
        active = bool(raw_draft.get('active', False))

        opts_in = raw_draft.get('options') if isinstance(raw_draft.get('options'), dict) else {}
        aliases = {}
        used_names = set()
        for k in fields:
            al = (opts_in.get('aliases') or {}).get(k)
            if isinstance(al, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,47}', al) and al not in used_names:
                aliases[k] = al
                used_names.add(al)
            else:
                used_names.add(k)

        anonymous = bool(opts_in.get('anonymous', False))
        snap = _safe_snapshot()
        pool = (snap.get('links') if source == 'links' else snap.get('data')) or {}
        ids = [i for i in (opts_in.get('ids') or []) if isinstance(i, str) and i in pool]
        if anonymous:
            warnings.append('高风险提示：该接口开启了「允许匿名读取」，任何未认证访问者均可读取所选公开资源。')
            if not ids:
                ids = list(pool.keys())[:1]

        return {
            'slug': slug,
            'source': source,
            'fields': fields,
            'clients': clients,
            'rpm': rpm,
            'active': active,
            'options': {'aliases': aliases, 'anonymous': anonymous, 'ids': ids},
        }, warnings

    if scene == 'mcp_instance':
        slug = re.sub(r'[^a-z0-9-]', '-', str(raw_draft.get('slug') or 'mcp-ops').lower()).strip('-')[:24]
        if not slug or not slug[0].isalpha():
            slug = 'mcp-' + (slug or 'ops')[:20]
        rpm = _clamp_int(raw_draft.get('rpm'), 1, 600, 60)
        enabled = bool(raw_draft.get('enabled', True))
        methods = [m for m in (raw_draft.get('methods') or ['key']) if m in ('key', 'oauth', 'hmac')]
        methods = list(dict.fromkeys(methods)) or ['key']

        valid_clients = {str(r['id']) for r in rows('select id from clients where p=?', p)}
        raw_grants = raw_draft.get('grants') if isinstance(raw_draft.get('grants'), dict) else {}
        grants = {}
        has_write = False
        for cid, tlist in raw_grants.items():
            scid = str(cid)
            if scid in valid_clients and isinstance(tlist, list):
                cleaned_tools = [t for t in dict.fromkeys(tlist) if t in mcp_mod.TOOLS]
                if cleaned_tools:
                    grants[scid] = cleaned_tools
                    if any(t in ('insert', 'run') for t in cleaned_tools):
                        has_write = True
        if has_write:
            warnings.append('权限提示：授权列表中包含写入/执行类工具（insert / run），请确认对应应用可信。')
        return {'slug': slug, 'rpm': rpm, 'enabled': enabled, 'methods': methods, 'grants': grants}, warnings

    if scene == 'business_table':
        tname = re.sub(r'[^a-z0-9_]', '_', str(raw_draft.get('name') or 'custom_table').lower()).strip('_')[:40]
        if not tname or not tname[0].isalpha():
            tname = 't_' + (tname or 'records')[:38]
        cols = []
        seen = set()
        for c in (raw_draft.get('cols') or []):
            if not isinstance(c, dict):
                continue
            cname = re.sub(r'[^a-z0-9_]', '_', str(c.get('name') or '').lower()).strip('_')[:40]
            ctype = c.get('type') if c.get('type') in ('text', 'number', 'bool') else 'text'
            if cname and cname not in seen:
                seen.add(cname)
                cols.append({'name': cname, 'type': ctype})
        if not cols:
            raise ValueError('AI 未能生成有效的数据表字段')
        return {'name': tname, 'cols': cols}, warnings

    if scene == 'business_bucket':
        stores = ('ecs', 'nas', 's3')
        primary = raw_draft.get('primary') if raw_draft.get('primary') in stores else 'ecs'
        mode = raw_draft.get('mode') if raw_draft.get('mode') in ('stage', 'fallback', 'reject') else 'stage'
        replica = raw_draft.get('replica') if raw_draft.get('replica') in stores and raw_draft.get('replica') != primary else ''
        fallback = raw_draft.get('fallback') if raw_draft.get('fallback') in stores else ('ecs' if primary != 'ecs' else 'nas')
        quota = _clamp_int(raw_draft.get('quota'), 1, 1048576, 256)
        stage = _clamp_int(raw_draft.get('stage'), 1, 65536, 64)
        days = _clamp_int(raw_draft.get('days'), 0, 3650, 0)
        cache = _clamp_int(raw_draft.get('cache'), 0, 65536, 0)
        enabled = bool(raw_draft.get('enabled', True))
        if days > 0:
            warnings.append(f'已设置文件保留 {days} 天，新上传文件到期后将被自动清理。')
        return {
            'primary': primary,
            'mode': mode,
            'replica': replica,
            'fallback': fallback,
            'quota': quota,
            'stage': stage,
            'days': days,
            'cache': cache,
            'enabled': enabled,
        }, warnings

    if scene == 'execution_job':
        usable_nodes = [
            r['id']
            for r in ex_mod.rows("select id from nodes where enabled=1 and (kind!='agent' or token is not null)")
        ]
        usable_set = set(usable_nodes)
        chosen = [n for n in (raw_draft.get('nodes') or []) if n in usable_set]
        chosen = list(dict.fromkeys(chosen))[:16]
        if not chosen and usable_nodes:
            chosen = [usable_nodes[0]]
        action = raw_draft.get('action') if raw_draft.get('action') in ex_mod.READ_ONLY else 'system'
        samples = _clamp_int(raw_draft.get('samples'), 1, 10, 1)
        gap = _clamp_int(raw_draft.get('gap'), 1, 30, 3)
        timeout = _clamp_int(raw_draft.get('timeout'), 5, 300, 30)
        parallel = _clamp_int(raw_draft.get('parallel'), 1, 4, 2)
        retries = _clamp_int(raw_draft.get('retries'), 0, 3, 1)
        min_timeout = (samples - 1) * gap + 5
        if timeout <= (samples - 1) * gap:
            timeout = min(300, min_timeout)
            warnings.append(f'采样总耗时超出原超时设置，已自动将单次超时调整为 {timeout} 秒。')
        return {
            'nodes': chosen,
            'action': action,
            'samples': samples,
            'gap': gap,
            'timeout': timeout,
            'parallel': parallel,
            'retries': retries,
        }, warnings

    if scene == 'deploy_env':
        entries = []
        raw_entries = raw_draft.get('entries') if isinstance(raw_draft.get('entries'), list) else []
        for item in raw_entries:
            if not isinstance(item, dict):
                continue
            k = str(item.get('key') or '').strip()
            if k not in ENV_ALLOWED_KEYS:
                continue
            v = item.get('value', '')
            if k in ENV_JSON_KEYS:
                if isinstance(v, (dict, list)):
                    v_str = json.dumps(v, ensure_ascii=False, separators=(',', ':'))
                else:
                    parsed = json.loads(str(v))
                    v_str = json.dumps(parsed, ensure_ascii=False, separators=(',', ':'))
            else:
                v_str = str(v).replace('\r', '').replace('\n', '').strip()
            comment = str(item.get('comment') or '').replace('\r', '').replace('\n', '').strip()[:80]
            entries.append({'key': k, 'value': v_str, 'comment': comment})
        if not entries:
            raise ValueError('AI 未能生成有效的 .env 配置项')
        lines = []
        for e in entries:
            if e['comment']:
                lines.append('# ' + e['comment'])
            lines.append(f"{e['key']}={e['value']}")
        return {'entries': entries, 'text': '\n'.join(lines)}, warnings

    raise ValueError('不支持的配置场景')


def generate_endpoint():
    x = f.request.json or {}
    scene = str(x.get('scene') or '').strip()
    prompt = str(x.get('prompt') or '').strip()
    ctx = x.get('context') if isinstance(x.get('context'), dict) else {}
    history = x.get('history') if isinstance(x.get('history'), list) else []
    config_id = str(x.get('config_id') or '').strip()

    if not prompt or len(prompt) > 4000:
        return f.jsonify(error='请输入 1–4000 字的配置需求描述'), 400

    cfg = _load_raw_config()
    profile = _find_config(cfg, config_id) if config_id else _find_config(cfg, cfg['active_id'])
    if not profile:
        return f.jsonify(error='请先在偏好设置中创建并启用模型配置'), 400

    provider = profile['provider']
    model = (profile.get('model') or '').strip()
    protocol = profile.get('protocol') or 'chat'
    reasoning_effort = profile.get('reasoning_effort') or 'default'

    if not model:
        return f.jsonify(error='请先为当前模型配置填写模型名称'), 400

    try:
        base_url = _validate_base_url(profile.get('base_url'))
        headers = resolve_auth(profile)
        system_prompt = _scene_prompt_and_context(scene, ctx)
    except NotImplementedError as exc:
        return f.jsonify(error=str(exc)), 501
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    headers['Content-Type'] = 'application/json'

    messages = []
    for h in history[-8:]:
        if isinstance(h, dict) and h.get('role') in ('user', 'assistant') and h.get('content'):
            messages.append({'role': h['role'], 'content': str(h['content'])[:4000]})
    messages.append({'role': 'user', 'content': prompt})

    if protocol == 'responses':
        url = base_url + '/responses'
        payload = build_responses_payload(provider, model, reasoning_effort, system_prompt, messages)
    else:
        url = base_url + '/chat/completions'
        payload = build_chat_payload(provider, model, reasoning_effort, system_prompt, messages)

    t0 = time.monotonic()
    try:
        resp = _request(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
    except requests.Timeout:
        return f.jsonify(error='模型响应超时，请重试或降低推理等级'), 504
    except requests.RequestException as exc:
        return f.jsonify(error=f'调用模型接口失败：{exc.__class__.__name__}'), 502
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    if not resp.ok:
        detail = ''
        try:
            err_body = resp.json()
            if isinstance(err_body, dict):
                e = err_body.get('error')
                detail = e.get('message', '') if isinstance(e, dict) else str(e or '')
        except ValueError:
            detail = resp.text[:200]
        hint = ''
        if resp.status_code == 404 and protocol == 'responses':
            hint = '（该接口可能不支持 Responses API，请尝试切换为 Chat Completions）'
        return f.jsonify(error=f'模型接口返回 HTTP {resp.status_code}{hint}' + (f'：{detail[:240]}' if detail else '')), 502

    try:
        body = resp.json()
        if protocol == 'responses':
            content, reasoning, usage = parse_responses_response(body)
        else:
            content, reasoning, usage = parse_chat_response(body)
        parsed = extract_json_object(content)
        raw_draft = parsed.get('draft') if isinstance(parsed.get('draft'), dict) else parsed
        summary = str(parsed.get('summary') or '已根据您的需求生成配置草稿，请核对后应用。').strip()
        draft, warnings = validate_scene_draft(scene, raw_draft, ctx)
    except Exception as exc:
        return f.jsonify(error=f'解析或校验 AI 输出失败：{exc}', reasoning=locals().get('reasoning', '')), 422

    return {
        'summary': summary,
        'draft': draft,
        'warnings': warnings,
        'reasoning': reasoning,
        'usage': usage,
        'meta': {
            'config_id': profile['id'],
            'config_name': profile['name'],
            'provider': provider,
            'protocol': protocol,
            'model': model,
            'reasoning_effort': reasoning_effort,
            'ms': elapsed_ms,
        },
        'assistant_text': json.dumps({'summary': summary, 'draft': draft}, ensure_ascii=False),
    }
