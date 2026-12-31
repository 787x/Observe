"""ECS service management, auto-discovery, and Home shortcut pinning."""
import json
import re
import socket
import sqlite3
import flask as f
import home

SOCK_PATH = '/run/observe-svcctl.sock'
UNIT_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9@_.-]{0,119}\.service$')
DOCKER_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$')
ID_RE = re.compile(r'^[a-zA-Z0-9_-]{1,32}$')
URL_RE = re.compile(r'^https?://[^\s<>"\']{1,500}$')

DEFAULT_HOME_SHORTCUTS = []
INITIAL_SERVICES = []


def init(ns):
    global sql, rows, get, put, log
    sql, rows, get, put, log = [ns[k] for k in ('sql', 'rows', 'get', 'put', 'log')]
    app = ns['app']
    with app.app_context():
        sql("""
            create table if not exists managed_services(
                id text primary key,
                name text not null,
                kind text not null,
                target text not null,
                group_name text default '业务服务',
                note text default '',
                readonly integer default 0,
                links_json text default '[]',
                sort_order integer default 100,
                unique(kind, target)
            )
        """)
        if get('services_seeded') != '1' and not sql('select 1 from managed_services limit 1').fetchone():
            for row in INITIAL_SERVICES:
                sql(
                    'insert or ignore into managed_services(id,name,kind,target,group_name,note,readonly,links_json,sort_order) values(?,?,?,?,?,?,?,?,?)',
                    row[0], row[1], row[2], row[3], row[4], row[5], row[6], json.dumps(row[7], ensure_ascii=False), row[8],
                )
            put('services_seeded', '1')
    app.add_url_rule('/api/services', 'services_api', endpoint, methods=['GET', 'POST'])


def call_helper(payload, timeout=24):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(SOCK_PATH)
        s.sendall((json.dumps(payload, ensure_ascii=False) + '\n').encode('utf-8'))
        s.shutdown(socket.SHUT_WR)
        chunks = []
        total = 0
        while True:
            buf = s.recv(16384)
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
            if total > 524288:
                break
        raw = b''.join(chunks).decode('utf-8', errors='replace').strip()
        return json.loads(raw) if raw else dict(ok=False, code=503, error='empty helper response')
    except OSError:
        f.abort(503)
    except ValueError:
        f.abort(503)
    finally:
        s.close()


def validate_links(links):
    if links is None:
        return []
    if not isinstance(links, list) or len(links) > 6:
        raise ValueError('invalid links')
    clean = []
    for lnk in links:
        if not isinstance(lnk, dict):
            raise ValueError('invalid link')
        url = str(lnk.get('url', '')).strip()
        label = str(lnk.get('label', '')).strip()
        scope = lnk.get('scope', 'auto')
        if not URL_RE.fullmatch(url):
            raise ValueError('invalid url')
        if len(label) > 24 or scope not in ('auto', 'private', 'public'):
            raise ValueError('invalid link meta')
        clean.append(dict(url=url, label=label, scope=scope))
    return clean


def current_shortcuts():
    saved = json.loads(get('home_shortcuts') or 'null')
    if isinstance(saved, list) and saved:
        return saved
    return json.loads(json.dumps(DEFAULT_HOME_SHORTCUTS))


def merge_row(row, live):
    links = json.loads(row['links_json'] or '[]')
    protected = bool(live.get('protected')) if live else False
    return dict(
        id=row['id'],
        name=row['name'],
        kind=row['kind'],
        target=row['target'],
        group_name=row['group_name'],
        note=row['note'],
        readonly=bool(row['readonly']) or protected,
        protected=protected,
        links=links,
        sort_order=row['sort_order'],
        exists=bool(live.get('exists')) if live else False,
        active=bool(live.get('active')) if live else False,
        state=live.get('state', 'unknown') if live else 'unknown',
        sub=live.get('sub', '') if live else '',
        enabled=bool(live.get('enabled')) if live else False,
        unit_file_state=live.get('unit_file_state', '') if live else '',
        description=live.get('description', '') if live else '',
        pid=live.get('pid') if live else None,
        memory=live.get('memory') if live else None,
        started=live.get('started', '') if live else '',
        ports=live.get('ports', []) if live else [],
        suggested_links=live.get('suggested_links', []) if live else [],
    )


def endpoint():
    if f.request.method == 'GET':
        log_id = f.request.args.get('logs', '').strip()
        if log_id:
            row = sql('select * from managed_services where id=?', log_id).fetchone()
            if not row:
                f.abort(404)
            lines = f.request.args.get('lines', 80, type=int) or 80
            res = call_helper(dict(op='logs', kind=row['kind'], target=row['target'], lines=max(1, min(200, lines))))
            if res.get('code') == 403:
                f.abort(403)
            return dict(ok=bool(res.get('ok')), id=log_id, name=row['name'], target=row['target'], logs=res.get('logs', ''), error=res.get('error', ''))

        if f.request.args.get('discover') == '1':
            res = call_helper(dict(op='discover'))
            if not res.get('ok'):
                f.abort(503)
            managed_keys = {(r['kind'], r['target']) for r in rows('select kind,target from managed_services')}
            items = []
            for it in res.get('items', []):
                it['managed'] = (it.get('kind'), it.get('target')) in managed_keys
                items.append(it)
            return dict(ok=True, items=items)

        db_rows = rows('select * from managed_services order by readonly asc, sort_order asc, name asc')
        req_items = [dict(kind=r['kind'], target=r['target']) for r in db_rows]
        live_map = {}
        for offset in range(0, len(req_items), 60):
            res = call_helper(dict(op='inspect', items=req_items[offset:offset + 60]))
            if not res.get('ok'):
                f.abort(503)
            for it in res.get('items', []):
                live_map[(it['kind'], it['target'])] = it
        pinned_ids = [s['id'] for s in current_shortcuts()]
        return dict(
            ok=True,
            items=[merge_row(r, live_map.get((r['kind'], r['target']))) for r in db_rows],
            pinned_ids=pinned_ids,
        )

    x = f.request.json or {}
    op = x.get('op')

    if op == 'control':
        sid = str(x.get('id', '')).strip()
        action = str(x.get('action', '')).strip()
        if action not in ('start', 'stop', 'restart', 'enable', 'disable'):
            f.abort(400)
        row = sql('select * from managed_services where id=?', sid).fetchone()
        if not row:
            f.abort(404)
        if row['readonly']:
            f.abort(403)
        res = call_helper(dict(op=action, kind=row['kind'], target=row['target']))
        if res.get('code') == 403:
            f.abort(403)
        if res.get('code') == 400:
            f.abort(400)
        ok = bool(res.get('ok'))
        log(f"服务管理 {action} {row['name']} ({row['target']}) · {'成功' if ok else '失败'}")
        merged = merge_row(dict(row), res.get('item'))
        return dict(ok=ok, item=merged, error=res.get('error', ''))

    if op == 'save':
        kind = str(x.get('kind', '')).strip()
        target = str(x.get('target', '')).strip()
        name = str(x.get('name', '')).strip()
        group_name = str(x.get('group_name', '业务服务')).strip() or '业务服务'
        note = str(x.get('note', '')).strip()
        readonly = 1 if x.get('readonly') else 0
        raw_order = str(x.get('sort_order', 100))
        if not re.fullmatch(r'-?[0-9]{1,10}', raw_order):
            f.abort(400)
        sort_order = int(raw_order)
        if not -(2**31) <= sort_order < 2**31:
            f.abort(400)
        if kind == 'systemd' and not target.endswith('.service'):
            target += '.service'
        if kind == 'systemd' and not UNIT_RE.fullmatch(target):
            f.abort(400)
        if kind == 'docker' and not DOCKER_RE.fullmatch(target):
            f.abort(400)
        if kind not in ('systemd', 'docker') or not 1 <= len(name) <= 40 or len(group_name) > 24 or len(note) > 80:
            f.abort(400)
        try:
            links = validate_links(x.get('links', []))
        except ValueError:
            f.abort(400)
        sid = str(x.get('id', '')).strip()
        if not sid:
            base = target[:-8] if kind == 'systemd' and target.endswith('.service') else target
            sid = re.sub(r'[^a-zA-Z0-9_-]+', '-', base.lower()).strip('-')[:32] or 'svc'
        if not ID_RE.fullmatch(sid):
            f.abort(400)
        existing = sql('select id from managed_services where id=?', sid).fetchone()
        try:
            if existing:
                sql(
                    'update managed_services set name=?,kind=?,target=?,group_name=?,note=?,readonly=?,links_json=?,sort_order=? where id=?',
                    name, kind, target, group_name, note, readonly, json.dumps(links, ensure_ascii=False), sort_order, sid,
                )
            else:
                sql(
                    'insert into managed_services(id,name,kind,target,group_name,note,readonly,links_json,sort_order) values(?,?,?,?,?,?,?,?,?)',
                    sid, name, kind, target, group_name, note, readonly, json.dumps(links, ensure_ascii=False), sort_order,
                )
        except sqlite3.IntegrityError:
            f.abort(409)
        log(f"服务管理 {'更新' if existing else '纳管'} {name} ({target})")
        return dict(ok=True, id=sid)

    if op == 'delete':
        sid = str(x.get('id', '')).strip()
        row = sql('select name,target from managed_services where id=?', sid).fetchone()
        if not row:
            f.abort(404)
        sql('delete from managed_services where id=?', sid)
        log(f"服务管理 移除纳管 {row['name']} ({row['target']})")
        return dict(ok=True)

    if op == 'pin_home':
        sid = str(x.get('id', '')).strip()
        row = sql('select * from managed_services where id=?', sid).fetchone()
        if not row:
            f.abort(404)
        links = json.loads(row['links_json'] or '[]')
        if not links:
            f.abort(400)
        shortcuts = current_shortcuts()
        entry = dict(
            id=row['id'],
            name=row['name'][:40],
            group=(row['group_name'] or '业务服务')[:24],
            note=(row['note'] or '')[:80],
            timeout=1200,
            links=links[:6],
        )
        idx = next((i for i, item in enumerate(shortcuts) if item.get('id') == row['id']), -1)
        if idx >= 0:
            shortcuts[idx] = entry
        else:
            shortcuts.append(entry)
        try:
            clean = home.validate_shortcuts(shortcuts)
        except ValueError:
            f.abort(400)
        put('home_shortcuts', json.dumps(clean, ensure_ascii=False))
        log(f"服务管理 同步到首页快捷方式 {row['name']}")
        return dict(ok=True, pinned_ids=[s['id'] for s in clean], shortcuts=clean)

    f.abort(400)
