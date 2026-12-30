"""AI natural-language configuration assistant with OpenAI Chat/Responses, DeepSeek and MiMo adapters."""
from pathlib import Path
from urllib.parse import urlparse
import ipaddress
import json
import math
import re
import sys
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
import business as biz_mod

CONFIG_KEY = 'ai_config'
REQUEST_TIMEOUT = 90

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
        'key_url': 'https://platform.xiaomimimo.com',
        'key_label': '前往小米 MiMo 开放平台获取 API Key',
        'supports_chatgpt_oauth': False,
        'docs_note': '官方适配小米 MiMo（原生支持 Chat Completions 与 Responses API；Token Plan 订阅用户可将 Base URL 改为 https://token-plan-cn.xiaomimimo.com/v1）。',
    },
}

VALID_PROTOCOLS = ('chat', 'responses')
VALID_AUTH_MODES = ('api_key', 'chatgpt_oauth')
VALID_REASONING_LEVELS = ('default', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')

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


def init(ns):
    global sql, rows, get, put, log, data_fn
    sql = ns['sql']
    rows = ns['rows']
    get = ns['get']
    put = ns['put']
    log = ns['log']
    data_fn = ns['data']
    app = ns['app']
    app.add_url_rule('/api/ai/config', 'ai_config', config_endpoint, methods=['GET', 'POST'])
    app.add_url_rule('/api/ai/models', 'ai_models', models_endpoint, methods=['POST'])
    app.add_url_rule('/api/ai/generate', 'ai_generate', generate_endpoint, methods=['POST'])


def is_chat_model(model_id):
    if not isinstance(model_id, str):
        return False
    mid = model_id.strip()
    if not mid:
        return False
    if _NON_CHAT_MODEL_RE.search(mid):
        return False
    return True


def _default_profile(provider_id):
    meta = PROVIDERS[provider_id]
    return {
        'base_url': meta['base_url'],
        'model': '',
        'protocol': meta['default_protocol'],
        'reasoning_effort': 'default',
        'auth_mode': 'api_key',
        'api_key': '',
        'oauth_reservation': {
            'provider': 'chatgpt_subscription',
            'status': 'planned',
            'account_hint': '',
            'expires_at': 0,
        },
    }


def _load_raw_config():
    raw = {}
    try:
        raw = json.loads(get(CONFIG_KEY) or '{}')
    except (TypeError, ValueError):
        raw = {}
    active = raw.get('active_provider')
    if active not in PROVIDERS:
        active = 'openai'
    profiles = {}
    saved_profiles = raw.get('profiles') if isinstance(raw.get('profiles'), dict) else {}
    for pid in PROVIDERS:
        base = _default_profile(pid)
        item = saved_profiles.get(pid) if isinstance(saved_profiles.get(pid), dict) else {}
        for k in ('base_url', 'model', 'protocol', 'reasoning_effort', 'auth_mode', 'api_key'):
            if k in item and isinstance(item[k], str):
                base[k] = item[k]
        if base['protocol'] not in VALID_PROTOCOLS:
            base['protocol'] = PROVIDERS[pid]['default_protocol']
        if base['reasoning_effort'] not in VALID_REASONING_LEVELS:
            base['reasoning_effort'] = 'default'
        if base['auth_mode'] not in VALID_AUTH_MODES:
            base['auth_mode'] = 'api_key'
        if isinstance(item.get('oauth_reservation'), dict):
            base['oauth_reservation'].update({
                k: item['oauth_reservation'][k]
                for k in ('provider', 'status', 'account_hint', 'expires_at')
                if k in item['oauth_reservation']
            })
        profiles[pid] = base
    return {'active_provider': active, 'profiles': profiles}


def _mask_key(key):
    if not key:
        return ''
    if len(key) <= 8:
        return '*' * len(key)
    return key[:4] + '…' + key[-4:]


def _public_config(cfg):
    profiles = {}
    for pid, p in cfg['profiles'].items():
        profiles[pid] = {
            'base_url': p['base_url'],
            'model': p['model'],
            'protocol': p['protocol'],
            'reasoning_effort': p['reasoning_effort'],
            'auth_mode': p['auth_mode'],
            'has_key': bool(p['api_key']),
            'key_mask': _mask_key(p['api_key']),
            'oauth_reservation': p['oauth_reservation'],
        }
    active = cfg['active_provider']
    ap = cfg['profiles'][active]
    ready = bool(ap['base_url'] and ap['model'] and (
        (ap['auth_mode'] == 'api_key' and ap['api_key'])
    ))
    return {
        'active_provider': active,
        'ready': ready,
        'profiles': profiles,
        'providers': PROVIDERS,
    }


def _validate_base_url(url):
    u = str(url or '').strip().rstrip('/')
    if not u or len(u) > 256:
        raise ValueError('Base URL 不能为空且长度不超过 256')
    parsed = urlparse(u)
    if parsed.scheme not in ('https', 'http'):
        raise ValueError('Base URL 仅支持 https://（或本机 http://127.0.0.1 / localhost）')
    if parsed.username or parsed.password or not parsed.hostname:
        raise ValueError('Base URL 格式无效')
    host = parsed.hostname.lower()
    if host in ('169.254.169.254', 'metadata.google.internal'):
        raise ValueError('不允许访问元数据地址')
    if parsed.scheme == 'http':
        if host not in ('localhost', '127.0.0.1', '::1'):
            raise ValueError('非本机地址必须使用 https://')
    else:
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_link_local:
                raise ValueError('不允许访问链路本地地址')
        except ValueError as exc:
            if '不允许' in str(exc):
                raise
    return u


def resolve_auth(profile):
    """Resolve upstream auth headers. Reserves chatgpt_oauth for future subscription support."""
    mode = profile.get('auth_mode') or 'api_key'
    if mode == 'chatgpt_oauth':
        raise NotImplementedError('Sign in with ChatGPT（订阅额度认证）将在后续版本开放，当前请先使用 API Key。')
    key = (profile.get('api_key') or '').strip()
    if not key:
        raise ValueError('请先在偏好设置中配置模型 API Key')
    return {'Authorization': f'Bearer {key}'}


def config_endpoint():
    if f.request.method == 'GET':
        return _public_config(_load_raw_config())
    x = f.request.json or {}
    cfg = _load_raw_config()
    provider = str(x.get('provider') or cfg['active_provider']).strip()
    if provider not in PROVIDERS:
        f.abort(400)
    profile = cfg['profiles'][provider]

    if x.get('op') == 'clear_key':
        profile['api_key'] = ''
        put(CONFIG_KEY, json.dumps(cfg))
        log('清除 AI 密钥 · ' + provider)
        return _public_config(cfg)

    try:
        base_url = _validate_base_url(x.get('base_url', profile['base_url']))
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    protocol = str(x.get('protocol') or profile['protocol']).strip()
    if protocol not in VALID_PROTOCOLS:
        return f.jsonify(error='不支持的接口协议'), 400

    reasoning_effort = str(x.get('reasoning_effort') or profile['reasoning_effort']).strip()
    if reasoning_effort not in VALID_REASONING_LEVELS:
        return f.jsonify(error='不支持的推理等级'), 400

    auth_mode = str(x.get('auth_mode') or profile['auth_mode']).strip()
    if auth_mode not in VALID_AUTH_MODES:
        return f.jsonify(error='不支持的认证方式'), 400
    if auth_mode == 'chatgpt_oauth' and not PROVIDERS[provider]['supports_chatgpt_oauth']:
        return f.jsonify(error='仅 OpenAI 兼容预设支持预留 ChatGPT 订阅认证'), 400

    model = str(x.get('model', profile['model'])).strip()
    if len(model) > 128:
        return f.jsonify(error='模型名称过长'), 400

    profile['base_url'] = base_url
    profile['protocol'] = protocol
    profile['reasoning_effort'] = reasoning_effort
    profile['auth_mode'] = auth_mode
    profile['model'] = model

    if 'api_key' in x and isinstance(x['api_key'], str) and x['api_key'].strip():
        profile['api_key'] = x['api_key'].strip()

    if x.get('set_active', True):
        cfg['active_provider'] = provider

    put(CONFIG_KEY, json.dumps(cfg))
    log('更新 AI 模型配置 · ' + provider)
    return _public_config(cfg)


def models_endpoint():
    x = f.request.json or {}
    cfg = _load_raw_config()
    provider = str(x.get('provider') or cfg['active_provider']).strip()
    if provider not in PROVIDERS:
        return f.jsonify(error='未知的模型供应商'), 400
    saved = cfg['profiles'][provider]
    try:
        base_url = _validate_base_url(x.get('base_url') or saved['base_url'])
    except ValueError as exc:
        return f.jsonify(error=str(exc)), 400

    temp_profile = dict(saved)
    if isinstance(x.get('api_key'), str) and x['api_key'].strip():
        temp_profile['api_key'] = x['api_key'].strip()
    elif base_url != (saved.get('base_url') or '').strip().rstrip('/'):
        # Never forward a previously saved API key to a different unverified base_url
        temp_profile['api_key'] = ''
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
        resp = requests.get(url, headers=headers, timeout=20, allow_redirects=False)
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

    # Deduplicate preserving sort order
    unique_ids = sorted(set(raw_ids))
    filtered = [m for m in unique_ids if is_chat_model(m)]
    return {
        'models': filtered,
        'total': len(unique_ids),
        'excluded': len(unique_ids) - len(filtered),
    }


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
    # Strip markdown code fences if present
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
            '  "sub": "订阅ID字符串或空串" (event 模式),\n'
            '  "topic": "如 release / push" (event 模式),\n'
            '  "steps": [\n'
            '    // 支持的 kind:\n'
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
            '  "active": false (默认不立即发布，除非用户明确要求发布),\n'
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
            '  "mode": "stage"(主存离线时暂存) | "fallback"(切换备用) | "reject"(拒绝),\n'
            '  "replica": "" | "ecs" | "nas" | "s3" (不能与 primary 相同),\n'
            '  "fallback": "ecs" | "nas" | "s3" (mode 为 fallback 时不能与 primary 相同),\n'
            '  "quota": 配额MiB整数(1..2048),\n'
            '  "stage": 暂存上限MiB整数(0..512),\n'
            '  "days": 保留天数整数(0表示长期，0..3650),\n'
            '  "cache": 热缓存分钟数整数(0..1440)\n'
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
            '1. 仅使用合法的 Observe 环境变量（如 OBSERVE_PROFILE(minimal/standard/custom)、OBSERVE_ACCESS(local/private/ip/domain/external)、'
            'OBSERVE_PUBLIC_ORIGIN、OBSERVE_TLS_MODE(auto/existing)、OBSERVE_ACME_EMAIL、OBSERVE_SSH_TARGETS、OBSERVE_DDNS_RECORDS、OBSERVE_LINKS、OBSERVE_PING_TARGETS、OBSERVE_NAS_SSH_TARGET、OBSERVE_NAS_STORE_ROOT 等）。\n'
            '2. OBSERVE_SSH_TARGETS / OBSERVE_DDNS_RECORDS / OBSERVE_LINKS 的 value 必须是严格合法的单行紧凑 JSON 字符串，例如：\n'
            '   OBSERVE_SSH_TARGETS={"edge":"monitor@edge.example.org"}\n'
            '   OBSERVE_DDNS_RECORDS={"edge":{"app.example.org":["应用","https",443]}}\n'
            '   OBSERVE_LINKS={"uplink":["ecs","本机出口"]}\n'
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

        # Fix out-of-range condition jumps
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
                    sub = sorted(valid_subs)[0]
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
        raw_aliases = opts_in.get('aliases') if isinstance(opts_in.get('aliases'), dict) else {}
        aliases = {}
        candidates = {}
        used_names = set()
        for k in fields:
            al = raw_aliases.get(k)
            if isinstance(al, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,47}', al) and al != k:
                candidates[k] = al
            else:
                used_names.add(k)
        for k in fields:
            al = candidates.get(k)
            if not al:
                continue
            if al not in used_names:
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
            if not isinstance(c, dict) or len(cols) >= 32:
                continue
            cname = re.sub(r'[^a-z0-9_]', '_', str(c.get('name') or '').lower()).strip('_')[:40]
            if not cname:
                continue
            if not cname[0].isalpha():
                cname = ('c_' + cname)[:40]
            if cname in ('id', 'created'):
                continue
            ctype = c.get('type') if c.get('type') in ('text', 'number', 'bool') else 'text'
            if cname not in seen:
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
        if mode == 'fallback' and fallback == primary:
            fallback = 'ecs' if primary != 'ecs' else 'nas'
            warnings.append(f'备用存储不能与主存储相同，已自动调整备用存储为 {fallback}。')
        quota = _clamp_int(raw_draft.get('quota'), 1, 2048, 256)
        stage = _clamp_int(raw_draft.get('stage'), 0, 512, 64)
        days = _clamp_int(raw_draft.get('days'), 0, 3650, 0)
        cache = _clamp_int(raw_draft.get('cache'), 0, 1440, 0)
        enabled = bool(raw_draft.get('enabled', True))
        if days > 0:
            warnings.append(f'已设置文件保留 {days} 天，新上传文件到期后将被自动清理。')
        if 's3' in (primary, replica, fallback):
            try:
                has_s3 = bool(biz_mod.q('select 1 from cloud').fetchone())
            except Exception:
                has_s3 = False
            if not has_s3:
                warnings.append('草稿使用了 Amazon S3，请先在页面上方配置并保存 S3 凭据后再保存此策略。')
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

    if not prompt or len(prompt) > 4000:
        return f.jsonify(error='请输入 1–4000 字的配置需求描述'), 400

    cfg = _load_raw_config()
    provider = cfg['active_provider']
    profile = cfg['profiles'][provider]
    model = (profile.get('model') or '').strip()
    protocol = profile.get('protocol') or 'chat'
    reasoning_effort = profile.get('reasoning_effort') or 'default'

    if not model:
        return f.jsonify(error='请先在偏好设置中选择或填写模型名称'), 400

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
        resp = requests.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT, allow_redirects=False)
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
            'provider': provider,
            'protocol': protocol,
            'model': model,
            'reasoning_effort': reasoning_effort,
            'ms': elapsed_ms,
        },
        'assistant_text': json.dumps({'summary': summary, 'draft': draft}, ensure_ascii=False),
    }
