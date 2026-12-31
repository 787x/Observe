"""Per-device power schedule and alert suppression policy."""
from datetime import datetime, timedelta, timezone
import re
import time

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None
    ZoneInfoNotFoundError = Exception

VALID_MODES = ('always_on', 'scheduled', 'on_demand')
VALID_ACTIONS = ('skip', 'probe')
DEFAULT_SUPPRESS = {
    'offline': True,
    'heartbeat': True,
    'ddns': True,
    'links': True,
    'home_todo': True,
}
TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')
TZ_RE = re.compile(r'^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+){0,2}$')
_FALLBACK_OFFSETS = {
    'UTC': timezone.utc,
    'Etc/UTC': timezone.utc,
    'Asia/Shanghai': timezone(timedelta(hours=8)),
    'Asia/Chongqing': timezone(timedelta(hours=8)),
    'Asia/Hong_Kong': timezone(timedelta(hours=8)),
    'Asia/Taipei': timezone(timedelta(hours=8)),
    'Asia/Singapore': timezone(timedelta(hours=8)),
    'Asia/Tokyo': timezone(timedelta(hours=9)),
    'Asia/Seoul': timezone(timedelta(hours=9)),
}


def resolve_tz(name):
    if not isinstance(name, str):
        raise ValueError('时区格式无效')
    tz_name = name.strip()
    if not tz_name or len(tz_name) > 64 or not TZ_RE.fullmatch(tz_name):
        raise ValueError('时区格式无效')
    if ZoneInfo is not None:
        try:
            return ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            if tz_name in _FALLBACK_OFFSETS:
                return _FALLBACK_OFFSETS[tz_name]
            raise ValueError('不支持的时区：' + tz_name)
    if tz_name in _FALLBACK_OFFSETS:
        return _FALLBACK_OFFSETS[tz_name]
    raise ValueError('不支持的时区：' + tz_name)


def default_schedule():
    return {
        'mode': 'always_on',
        'timezone': 'Asia/Shanghai',
        'windows': [],
        'grace_before': 5,
        'grace_after': 10,
        'window_action': 'skip',
        'probe_interval': 300,
        'clear_active_on_window': False,
        'suppress': dict(DEFAULT_SUPPRESS),
    }


def _to_int(val, lo, hi, msg):
    if isinstance(val, bool) or not isinstance(val, (int, str)):
        raise ValueError(msg)
    try:
        num = int(val)
    except (TypeError, ValueError):
        raise ValueError(msg)
    if not lo <= num <= hi:
        raise ValueError(msg)
    return num


def validate_schedule(raw):
    if raw is None:
        return default_schedule()
    if not isinstance(raw, dict):
        raise ValueError('开关机策略格式无效')
    base = default_schedule()
    mode = str(raw.get('mode', base['mode'])).strip()
    if mode not in VALID_MODES:
        raise ValueError('不支持的开关机策略模式')
    tz_name = str(raw.get('timezone', base['timezone'])).strip() or base['timezone']
    resolve_tz(tz_name)
    grace_before = _to_int(raw.get('grace_before', base['grace_before']), 0, 180, '关机前宽限为 0 至 180 分钟')
    grace_after = _to_int(raw.get('grace_after', base['grace_after']), 0, 180, '开机后宽限为 0 至 180 分钟')
    window_action = str(raw.get('window_action', base['window_action'])).strip()
    if window_action not in VALID_ACTIONS:
        raise ValueError('不支持的窗口内采集策略')
    probe_interval = _to_int(raw.get('probe_interval', base['probe_interval']), 60, 86400, '窗口探测间隔为 60 至 86400 秒')
    clear_active = raw.get('clear_active_on_window', base['clear_active_on_window'])
    if not isinstance(clear_active, bool):
        raise ValueError('自动静默已触发告警开关必须为布尔值')

    raw_suppress = raw.get('suppress')
    if raw_suppress is None:
        suppress = dict(DEFAULT_SUPPRESS)
    elif isinstance(raw_suppress, dict):
        suppress = {}
        for key, default_val in DEFAULT_SUPPRESS.items():
            val = raw_suppress.get(key, default_val)
            if not isinstance(val, bool):
                raise ValueError('静默开关必须为布尔值')
            suppress[key] = val
    else:
        raise ValueError('静默范围配置无效')

    raw_windows = raw.get('windows', [])
    if not isinstance(raw_windows, list) or len(raw_windows) > 14:
        raise ValueError('关机时段最多配置 14 条')
    windows = []
    for item in raw_windows:
        if not isinstance(item, dict):
            raise ValueError('关机时段格式无效')
        raw_days = item.get('days')
        if not isinstance(raw_days, list) or not raw_days:
            raise ValueError('每条关机时段至少选择一个星期')
        days = []
        for d in raw_days:
            day_num = _to_int(d, 1, 7, '星期必须为 1 至 7')
            if day_num not in days:
                days.append(day_num)
        days.sort()
        start = str(item.get('start', '')).strip()
        end = str(item.get('end', '')).strip()
        if not TIME_RE.fullmatch(start) or not TIME_RE.fullmatch(end):
            raise ValueError('时间格式须为 HH:MM（00:00–23:59）')
        label = str(item.get('label', '')).strip()
        if len(label) > 48 or any(ch in label for ch in '\r\n'):
            raise ValueError('时段备注最长 48 字且不可换行')
        windows.append({'days': days, 'start': start, 'end': end, 'label': label})

    if mode == 'scheduled' and not windows:
        raise ValueError('按计划关机模式至少需要配置一条关机时段')

    return {
        'mode': mode,
        'timezone': tz_name,
        'windows': windows,
        'grace_before': grace_before,
        'grace_after': grace_after,
        'window_action': window_action,
        'probe_interval': probe_interval,
        'clear_active_on_window': clear_active,
        'suppress': suppress,
    }


def normalize_schedule(device_or_sched):
    raw = device_or_sched.get('schedule') if isinstance(device_or_sched, dict) and 'schedule' in device_or_sched else device_or_sched
    if not isinstance(raw, dict):
        return default_schedule()
    try:
        return validate_schedule(raw)
    except ValueError:
        return default_schedule()


def _parse_hm(text):
    h, m = text.split(':')
    return int(h), int(m)


def evaluate_window(device_or_sched, ts=None):
    sched = normalize_schedule(device_or_sched)
    mode = sched['mode']
    result = {
        'mode': mode,
        'active_off': False,
        'in_window': False,
        'in_grace': False,
        'label': '',
        'window_action': sched['window_action'],
        'probe_interval': sched['probe_interval'],
        'clear_active_on_window': sched['clear_active_on_window'],
        'suppress': dict(sched['suppress']),
    }
    if mode == 'always_on':
        return result
    if mode == 'on_demand':
        result['active_off'] = True
        result['label'] = '按需开机'
        return result

    now_ts = time.time() if ts is None else float(ts)
    tz = resolve_tz(sched['timezone'])
    dt = datetime.fromtimestamp(now_ts, timezone.utc)
    local_date = dt.astimezone(tz).date()
    grace_before = timedelta(minutes=sched['grace_before'])
    grace_after = timedelta(minutes=sched['grace_after'])

    grace_hit = None
    spans = []
    # Probe freshness may extend just beyond two days (2 * 86400 + 30).
    offsets = (-3, -2, -1, 0, 1) if sched['window_action'] == 'probe' else (-2, -1, 0, 1)
    for w in sched['windows']:
        sh, sm = _parse_hm(w['start'])
        eh, em = _parse_hm(w['end'])
        full_day = (sh, sm) == (eh, em)
        if full_day:
            sh = sm = eh = em = 0
        desc = w['label'] or ('全天' if full_day else f"{w['start']}–{w['end']}")
        # A window ending late the next day can extend into a third date.
        for offset in offsets:
            anchor = local_date + timedelta(days=offset)
            if anchor.isoweekday() not in w['days']:
                continue
            w_start = datetime(anchor.year, anchor.month, anchor.day, sh, sm, tzinfo=tz).astimezone(timezone.utc)
            end_date = anchor if (eh, em) > (sh, sm) else anchor + timedelta(days=1)
            w_end = datetime(end_date.year, end_date.month, end_date.day, eh, em, tzinfo=tz).astimezone(timezone.utc)
            if w_start <= dt and sched['window_action'] == 'probe':
                spans.append((w_end, w_start))
            if w_start <= dt < w_end and not result['in_window']:
                result['window_start'] = w_start.timestamp()
                result['active_off'] = True
                result['in_window'] = True
                result['in_grace'] = False
                result['label'] = desc
                if sched['window_action'] == 'skip':
                    return result
            if w_start - grace_before <= dt < w_end + grace_after and grace_hit is None:
                grace_hit = desc

    if result['in_window']:
        # Adjacent and overlapping periods share one uninterrupted probe cadence.
        start = dt
        for end, begin in sorted(spans, reverse=True):
            if end < start:
                break
            start = min(start, begin)
        result['window_start'] = start.timestamp()
        return result
    if grace_hit is not None:
        result['active_off'] = True
        result['in_grace'] = True
        result['label'] = grace_hit + '（宽限）'
    return result
