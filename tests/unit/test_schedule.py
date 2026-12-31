import contextlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COLLECTOR_DIR = str(ROOT / 'collector')
BACKEND_DIR = str(ROOT / 'platform' / 'backend')
if COLLECTOR_DIR not in sys.path:
    sys.path.insert(0, COLLECTOR_DIR)

import schedule as sched_mod


def _ts_shanghai(year, month, day, hour, minute):
    tz = timezone(timedelta(hours=8))
    return datetime(year, month, day, hour, minute, tzinfo=tz).timestamp()


def _load_fresh_collector(monkeypatch, tmp_path):
    tmp = str(tmp_path)
    monkeypatch.setenv('OBSERVE_DATA_DIR', tmp)
    for mod in ('observe', 'fleet', 'ddns'):
        sys.modules.pop(mod, None)
    return tmp


def test_validate_schedule_defaults_and_normalization():
    d = sched_mod.validate_schedule(None)
    assert d['mode'] == 'always_on'
    assert d['timezone'] == 'Asia/Shanghai'
    assert d['clear_active_on_window'] is False
    assert d['suppress']['offline'] is True

    custom = sched_mod.validate_schedule({
        'mode': 'scheduled',
        'timezone': 'UTC',
        'windows': [{'days': [5, 1, 5], 'start': '23:30', 'end': '07:00', 'label': ' 夜间 '}],
        'grace_before': 3,
        'grace_after': 15,
        'window_action': 'probe',
        'probe_interval': 600,
        'clear_active_on_window': True,
        'suppress': {'offline': True, 'heartbeat': False, 'ddns': True, 'links': False, 'home_todo': True},
    })
    assert custom['windows'][0]['days'] == [1, 5]
    assert custom['windows'][0]['label'] == '夜间'
    assert custom['clear_active_on_window'] is True
    assert custom['suppress']['heartbeat'] is False


@pytest.mark.parametrize('payload', [
    {'mode': 'unknown'},
    {'mode': 'scheduled', 'windows': [{'days': [1.9], 'start': '01:00', 'end': '02:00'}]},
    {'grace_before': 0.5},
    {'grace_after': 1.5},
    {'probe_interval': 300.5},
    {'mode': 'scheduled', 'windows': []},
    {'mode': 'scheduled', 'timezone': 'Invalid/Zone_XYZ', 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'windows': [{'days': [], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'windows': [{'days': [8], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'windows': [{'days': [1], 'start': '25:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'grace_before': -1, 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'grace_after': 181, 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'window_action': 'invalid', 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'probe_interval': 30, 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'clear_active_on_window': 'false', 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'suppress': {'offline': 'yes'}, 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}]},
    {'mode': 'scheduled', 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00'}] * 15},
    {'mode': 'scheduled', 'windows': [{'days': [1], 'start': '01:00', 'end': '02:00', 'label': 'line1\nline2'}]},
])
def test_validate_schedule_rejects_invalid(payload):
    with pytest.raises(ValueError):
        sched_mod.validate_schedule(payload)


def test_evaluate_window_overnight_sunday_to_monday_and_grace():
    # 2026-12-27 is Sunday (isoweekday=7), 2026-12-28 is Monday (isoweekday=1)
    sched = sched_mod.validate_schedule({
        'mode': 'scheduled',
        'timezone': 'Asia/Shanghai',
        'windows': [{'days': [7], 'start': '23:30', 'end': '07:00', 'label': '周日夜间'}],
        'grace_before': 5,
        'grace_after': 10,
    })
    assert not sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 27, 23, 20))['active_off']
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 27, 23, 26))
    assert r['active_off'] and r['in_grace'] and not r['in_window']
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 28, 3, 15))
    assert r['active_off'] and r['in_window'] and not r['in_grace']
    assert r['label'] == '周日夜间'
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 28, 7, 5))
    assert r['active_off'] and r['in_grace'] and not r['in_window']
    assert not sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 28, 7, 15))['active_off']


def test_evaluate_window_fullday_and_grace_crossing_midnight():
    # 2026-12-26 is Saturday (6), 2026-12-28 is Monday (1), 2026-12-29 is Tuesday (2)
    sched = sched_mod.validate_schedule({
        'mode': 'scheduled',
        'timezone': 'Asia/Shanghai',
        'windows': [
            {'days': [6], 'start': '00:00', 'end': '00:00', 'label': '周六全天'},
            {'days': [2], 'start': '00:02', 'end': '06:00', 'label': '周二凌晨'},
        ],
        'grace_before': 5,
        'grace_after': 0,
    })
    assert sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 26, 14, 0))['in_window']
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 28, 23, 58))
    assert r['active_off'] and r['in_grace']


def test_grace_after_reaches_third_calendar_day():
    sched = {
        'mode': 'scheduled', 'grace_after': 90,
        'windows': [{'days': [1], 'start': '23:45', 'end': '23:30'}],
    }
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 30, 0, 5))
    assert r['active_off'] and r['in_grace'] and not r['in_window']
    assert not sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 30, 1, 0))['active_off']


def test_evaluate_window_on_demand_and_utc_timezone():
    sched = sched_mod.validate_schedule({'mode': 'on_demand'})
    r = sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, 28, 12, 0))
    assert r['active_off'] is True
    assert r['in_window'] is False
    assert r['mode'] == 'on_demand'

    utc_sched = sched_mod.validate_schedule({
        'mode': 'scheduled',
        'timezone': 'UTC',
        'windows': [{'days': [1], 'start': '10:00', 'end': '12:00'}],
        'grace_before': 0,
        'grace_after': 0,
    })
    # Monday 18:30 Shanghai == Monday 10:30 UTC
    assert sched_mod.evaluate_window(utc_sched, _ts_shanghai(2026, 12, 28, 18, 30))['in_window'] is True
    # Monday 10:30 Shanghai == Monday 02:30 UTC
    assert sched_mod.evaluate_window(utc_sched, _ts_shanghai(2026, 12, 28, 10, 30))['in_window'] is False


def test_fleet_change_persists_and_normalizes_legacy_devices(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet

        # Legacy row without schedule key in SQLite
        with contextlib.closing(observe.db()) as c:
            legacy = dict(id='old1', name='旧设备', user='obs', host='10.0.0.9', port=22, group='家庭', interval=60, enabled=True, limits={}, archived=False, legacy=True)
            c.execute('insert or replace into devices values(?,?)', ('old1', json.dumps(legacy)))
            c.commit()
        fleet.devices.clear()
        fleet.init(observe.db, observe.hosts, observe.names)
        assert fleet.devices['old1']['schedule']['mode'] == 'always_on'

        # Save valid schedule via fleet.change
        res = fleet.change({
            'op': 'save',
            'id': 'ecs',
            'name': '本机',
            'group': '本机',
            'interval': 60,
            'limits': {},
            'schedule': {
                'mode': 'scheduled',
                'timezone': 'Asia/Shanghai',
                'windows': [{'days': [1, 2, 3, 4, 5], 'start': '01:00', 'end': '06:00', 'label': '凌晨维护'}],
                'grace_before': 5,
                'grace_after': 10,
                'window_action': 'probe',
                'probe_interval': 300,
                'clear_active_on_window': False,
                'suppress': {'offline': True, 'heartbeat': True, 'ddns': True, 'links': True, 'home_todo': True},
            },
        }, observe.read)
        assert res['id'] == 'ecs'
        assert fleet.devices['ecs']['schedule']['mode'] == 'scheduled'
        assert fleet.devices['ecs']['schedule']['windows'][0]['label'] == '凌晨维护'

        # Invalid schedule is rejected without corrupting saved config
        with pytest.raises(ValueError):
            fleet.change({
                'op': 'save',
                'id': 'ecs',
                'name': '本机',
                'group': '本机',
                'interval': 60,
                'limits': {},
                'schedule': {'mode': 'scheduled', 'windows': []},
            }, observe.read)
        assert fleet.devices['ecs']['schedule']['mode'] == 'scheduled'
        if hasattr(observe, 'c'):
            observe.c.close()


def test_collector_evaluate_and_clear_active_policy(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet

        dev = {
            'id': 'nas1',
            'name': '家用 NAS',
            'user': 'obs',
            'host': '10.0.0.2',
            'port': 22,
            'group': '家庭',
            'interval': 60,
            'enabled': True,
            'limits': {'offline_checks': 2},
            'schedule': sched_mod.validate_schedule({
                'mode': 'scheduled',
                'timezone': 'Asia/Shanghai',
                'windows': [{'days': [1, 2, 3, 4, 5, 6, 7], 'start': '23:00', 'end': '07:00', 'label': '夜间关机'}],
                'grace_before': 5,
                'grace_after': 10,
                'clear_active_on_window': False,
            }),
            'archived': False,
        }
        fleet.save(dev)

        cfg = observe.config()
        cfg['smtp']['enabled'] = True

        # 1) Pre-window transient failure (1 < offline_checks=2) gets cleared upon entering window
        t_pre = int(_ts_shanghai(2026, 12, 28, 22, 50))
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_pre}, cfg)
            c.commit()
        assert observe.state['nas1']['counts'].get('采集失败') == 1
        t_off = int(_ts_shanghai(2026, 12, 28, 23, 30))
        observe.tick([('nas1', {'ok': False, 't': t_off})])
        assert observe.state['nas1']['counts'].get('采集失败') is None
        assert observe.state['nas1']['active'] == []
        with contextlib.closing(observe.db()) as c:
            assert c.execute('select count(*) from events where k=?', ('nas1',)).fetchone()[0] == 0
            assert c.execute('select count(*) from samples where k=?', ('nas1',)).fetchone()[0] == 0

        # 2) Outside off window & after grace_after (07:20): failures DO trigger offline alert
        t_on = int(_ts_shanghai(2026, 12, 29, 7, 20))
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_on}, cfg)
            assert '采集失败' not in observe.state['nas1']['active']  # fresh count=1, not carried over
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_on + 60}, cfg)
            c.commit()
        assert '采集失败' in observe.state['nas1']['active']

        # 3) Entering off window next night with clear_active_on_window=False: keep active alert
        t_night = int(_ts_shanghai(2026, 12, 29, 23, 30))
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_night}, cfg)
            c.commit()
        assert '采集失败' in observe.state['nas1']['active']

        # 4) Device powers on normally -> alert recovers; DDNS suppressed but cert_days<14 still alerts
        good_sample = {
            'ok': True, 't': t_night + 60, 'busy': 10.0, 'ram': 20.0, 'used': 30,
            'disk': {'/': [100, 30, 30]}, 'raid': [], 'container': [], 'smart': [],
            'btrfs': [], 'pool': [], 'links': {}, 'delta': [0, 0],
            'dns': [{'domain': 'nas.example.com', 'error': '查询失败', 'web_err': '连接超时', 'cert_ok': True, 'cert_days': 5}],
        }
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', good_sample, cfg)
            c.commit()
        assert '采集失败' not in observe.state['nas1']['active']
        assert '证书即将到期 nas.example.com' in observe.state['nas1']['active']
        assert not any(a.startswith(('DDNS ', 'Web 不可达 ')) for a in observe.state['nas1']['active'])

        # 5) With clear_active_on_window=True: entering window silences active offline alert
        dev['schedule']['clear_active_on_window'] = True
        fleet.save(dev)
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_on + 120}, cfg)
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_on + 180}, cfg)
            c.commit()
        assert '采集失败' in observe.state['nas1']['active']
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'nas1', {'ok': False, 't': t_night + 120}, cfg)
            c.commit()
        assert '采集失败' not in observe.state['nas1']['active']
        with contextlib.closing(observe.db()) as c:
            ev = [r[0] for r in c.execute('select msg from events where k=? order by rowid desc limit 1', ('nas1',))]
        assert ev and ev[0].startswith('静默 · ')
        if hasattr(observe, 'c'):
            observe.c.close()


def test_collector_granular_suppress_flags_and_report(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet

        monkeypatch.setitem(observe.cfg_env.LINKS, 'l1', ['box1', '主链路'])
        monkeypatch.setitem(observe.labels, 'l1', '主链路')
        dev = {
            'id': 'box1',
            'name': '工作站',
            'user': 'obs',
            'host': '10.0.0.3',
            'port': 22,
            'group': '办公',
            'interval': 60,
            'enabled': True,
            'limits': {'offline_checks': 1, 'high_checks': 1},
            'schedule': sched_mod.validate_schedule({
                'mode': 'on_demand',
                'suppress': {'offline': False, 'heartbeat': False, 'ddns': False, 'links': False, 'home_todo': True},
            }),
            'archived': False,
        }
        fleet.save(dev)
        cfg = observe.config()
        t_now = int(_ts_shanghai(2026, 12, 28, 12, 0))

        # With suppress flags disabled, offline / heartbeat / links / ddns still trigger
        with contextlib.closing(observe.db()) as c:
            c.execute('insert or replace into heartbeats values(?,?,?,?)', ('box1', t_now - 600, '1.2.3.4', '{}'))
            observe.evaluate(c, 'box1', {'ok': False, 't': t_now}, cfg)
            assert '疑似断网、停电或路由器离线（公网心跳超时）' in observe.state['box1']['active']
            observe.evaluate(c, 'box1', {
                'ok': True, 't': t_now + 60, 'busy': 5.0, 'ram': 10.0, 'used': 20,
                'disk': {'/': [100, 20, 20]}, 'raid': [], 'container': [], 'smart': [],
                'btrfs': [], 'pool': [], 'links': {'l1': [4, 0, 500.0]}, 'delta': [0, 0],
                'dns': [{'domain': 'box.example.com', 'error': 'NXDOMAIN'}],
            }, cfg)
            c.commit()
        active = set(observe.state['box1']['active'])
        assert '公网心跳超时（Tailscale 正常）' in active
        assert '主链路 丢包' in active
        assert '主链路 延迟过高' in active
        assert 'DDNS box.example.com NXDOMAIN' in active

        # Report annotates on_demand mode
        with contextlib.closing(observe.db()) as c:
            rep = observe.report(c, '2026-12-28')
        assert '按需开机' in rep
        if hasattr(observe, 'c'):
            observe.c.close()


def test_collector_api_power_states(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet

        t_window = _ts_shanghai(2026, 12, 28, 3, 0)
        monkeypatch.setattr(observe.time, 'time', lambda: t_window)

        fleet.save({
            'id': 'sched1', 'name': '定时机', 'user': 'u', 'host': '10.0.0.10', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': True, 'limits': {}, 'archived': False,
            'schedule': sched_mod.validate_schedule({
                'mode': 'scheduled',
                'windows': [{'days': [1, 2, 3, 4, 5, 6, 7], 'start': '00:00', 'end': '06:00', 'label': '深夜关机'}],
            }),
        })
        fleet.save({
            'id': 'ondem1', 'name': '按需机', 'user': 'u', 'host': '10.0.0.11', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': True, 'limits': {}, 'archived': False,
            'schedule': sched_mod.validate_schedule({'mode': 'on_demand'}),
        })
        fleet.save({
            'id': 'paused1', 'name': '暂停机', 'user': 'u', 'host': '10.0.0.12', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': False, 'limits': {}, 'archived': False,
            'schedule': sched_mod.default_schedule(),
        })
        fleet.save({
            'id': 'down1', 'name': '故障机', 'user': 'u', 'host': '10.0.0.13', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': True, 'limits': {}, 'archived': False,
            'schedule': sched_mod.default_schedule(),
        })
        fleet.save({
            'id': 'probe1', 'name': '探测机', 'user': 'u', 'host': '10.0.0.14', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': True, 'limits': {}, 'archived': False,
            'schedule': sched_mod.validate_schedule({
                'mode': 'scheduled',
                'window_action': 'probe',
                'probe_interval': 300,
                'windows': [{'days': [1, 2, 3, 4, 5, 6, 7], 'start': '00:00', 'end': '06:00', 'label': '深夜探测'}],
            }),
        })
        fleet.save({
            'id': 'nosup1', 'name': '不静默机', 'user': 'u', 'host': '10.0.0.15', 'port': 22,
            'group': '家', 'interval': 60, 'enabled': True, 'limits': {}, 'archived': False,
            'schedule': sched_mod.validate_schedule({
                'mode': 'scheduled',
                'windows': [{'days': [1, 2, 3, 4, 5, 6, 7], 'start': '00:00', 'end': '06:00'}],
                'suppress': {'offline': False, 'heartbeat': True, 'ddns': True, 'links': True, 'home_todo': True},
            }),
        })
        with contextlib.closing(observe.db()) as c:
            c.execute('insert or replace into samples values(?,?,?)', (int(t_window), 'ecs', json.dumps({'ok': True, 't': int(t_window)})))
            # probe1 responded 200s ago (> 150s normal threshold, < 630s probe threshold)
            c.execute('insert or replace into samples values(?,?,?)', (int(t_window) - 200, 'probe1', json.dumps({'ok': True, 't': int(t_window) - 200})))
            c.commit()

        payload = json.loads(observe.api().decode('utf-8'))['data']
        assert payload['ecs']['power_state'] == 'online'
        assert payload['ecs']['scheduled_off'] is False
        assert payload['ecs']['effective_interval'] == 60
        assert payload['sched1']['power_state'] == 'scheduled_off'
        assert payload['sched1']['scheduled_off'] is True
        assert payload['sched1']['schedule_label'] == '深夜关机'
        assert payload['ondem1']['power_state'] == 'on_demand_off'
        assert payload['ondem1']['scheduled_off'] is True
        assert payload['paused1']['power_state'] == 'paused'
        assert payload['down1']['power_state'] == 'offline'
        assert payload['down1']['scheduled_off'] is False
        assert payload['probe1']['effective_interval'] == 300
        assert payload['probe1']['power_state'] == 'online'
        assert payload['probe1']['scheduled_off'] is False
        assert payload['nosup1']['power_state'] == 'offline'
        assert payload['nosup1']['scheduled_off'] is False
        if hasattr(observe, 'c'):
            observe.c.close()


def test_tick_mutes_checks_crossing_either_window_edge(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs'].update(limits={'offline_checks': 1}, schedule={
            'mode': 'scheduled', 'grace_before': 0, 'grace_after': 0,
            'windows': [{'days': [1], 'start': '23:00', 'end': '07:00'}],
        })
        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        cfg['daily'] = False
        sent = []
        monkeypatch.setattr(observe, 'config', lambda: cfg)
        monkeypatch.setattr(observe, 'send', lambda _, title, body: sent.append(title))
        monkeypatch.setattr(observe.time, 'time', lambda: now)
        for edge in [(28, 23), (29, 7)]:
            now = int(_ts_shanghai(2026, 12, *edge, 0)) + 5
            observe.tick([('ecs', dict(ok=False, t=now - 10))])
            assert not observe.state['ecs']['active']
            assert not sent
        with contextlib.closing(observe.db()) as c:
            assert c.execute("select count(*) from samples where k='ecs'").fetchone()[0] == 0
        now += 60
        observe.tick([('ecs', dict(ok=False, t=now))])
        assert len(sent) == 1 and '采集失败' in sent[0]
        observe.c.close()


def test_muted_checks_recover_only_on_confirmed_success(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        monkeypatch.setitem(observe.labels, 'l1', '主链路')
        dev = observe.devices['ecs']
        dev['limits'] = {'high_checks': 1, 'offline_checks': 1}
        cfg = observe.config()
        t = int(_ts_shanghai(2026, 12, 28, 12, 0))
        good = dict(ok=True, disk={}, raid=[], container=[])
        domain = 'box.test'
        with contextlib.closing(observe.db()) as c:
            c.execute('insert into heartbeats values(?,?,?,?)', ('ecs', t-600, '127.0.0.1', '{}'))
            observe.evaluate(c, 'ecs', dict(good, t=t, links={'l1': [4, 1, 500]},
                dns=[dict(domain=domain, error='NXDOMAIN', web_err='连接失败')]), cfg)
            active = observe.state['ecs']['active']
            assert len(active) == 5
            dev['schedule'] = {'mode': 'on_demand'}
            observe.evaluate(c, 'ecs', dict(good, t=t+60, links={'l1': [4, 0, 0]},
                dns=[dict(domain=domain, error='查询失败')]), cfg)
            assert len(active) == 5
            c.execute('update heartbeats set t=? where k=?', (t+120, 'ecs'))
            observe.evaluate(c, 'ecs', dict(good, t=t+120, links={'l1': [4, 4, 10]},
                dns=[dict(domain=domain, error='', web_err='')]), cfg)
            assert active == []
            assert c.execute("select count(*) from events where msg like '恢复%'").fetchone()[0] == 5
        observe.c.close()


def test_probe_window_does_not_revive_stale_or_failed_samples(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs'].update(interval=60, schedule={
            'mode': 'scheduled', 'window_action': 'probe', 'probe_interval': 300,
            'windows': [{'days': [1], 'start': '23:00', 'end': '07:00'}],
        })
        now = int(_ts_shanghai(2026, 12, 28, 23, 0))
        monkeypatch.setattr(observe.time, 'time', lambda: now)

        def status():
            return json.loads(observe.api())['data']['ecs']

        good = dict(ok=True, disk={}, raid=[], container=[])
        observe.tick([('ecs', dict(good, t=now - 240))])
        assert status()['power_state'] == 'scheduled_off'
        observe.tick([('ecs', dict(good, t=now))])
        now += 300
        assert status()['power_state'] == 'online'
        observe.tick([('ecs', dict(ok=False, t=now))])
        failed = status()
        assert not failed['ok'] and failed['scheduled_off'] and failed['t'] == now
        with contextlib.closing(observe.db()) as c:
            assert c.execute("select count(*) from samples where k='ecs'").fetchone()[0] == 2
            saved = json.loads(c.execute("select data from state where k='ecs'").fetchone()[0])
            assert saved['silent_failure'] == now
        now += 300
        observe.tick([('ecs', dict(good, t=now))])
        assert status()['power_state'] == 'online'
        assert 'silent_failure' not in observe.state['ecs']
        observe.c.close()


@pytest.mark.parametrize('end,expected', [
    ('23:00', 'online'), ('23:05', 'online'), ('22:59', 'scheduled_off'),
])
def test_probe_freshness_across_window_boundaries(monkeypatch, tmp_path, end, expected):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        now = int(_ts_shanghai(2026, 12, 28, 23, 0))
        monkeypatch.setattr(observe.time, 'time', lambda: now)
        observe.devices['ecs'].update(interval=60, schedule={
            'mode': 'scheduled', 'window_action': 'probe', 'probe_interval': 900,
            'windows': [
                {'days': [1], 'start': '23:00', 'end': '02:00'},
                {'days': [1], 'start': '22:20', 'end': end},
            ],
        })
        observe.tick([('ecs', dict(ok=True, t=now-600, disk={}, raid=[], container=[]))])
        status = json.loads(observe.api())['data']['ecs']
        assert status['power_state'] == expected
        assert status['effective_interval'] == (900 if expected == 'online' else 60)
        observe.c.close()


def test_certificates_are_independent_of_ssh_and_require_confirmed_recovery(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs']['schedule'] = {'mode': 'on_demand'}
        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        t = int(_ts_shanghai(2026, 12, 28, 12, 0))
        expiry = '证书即将到期 a.test'
        invalid = '证书异常 b.test'
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'ecs', dict(ok=False, t=t, dns=[
                dict(domain='a.test', cert_ok=True, cert_days=1),
                dict(domain='b.test', cert_ok=False),
            ]), cfg)
            active = observe.state['ecs']['active']
            assert set(active) == {expiry, invalid}
            observe.evaluate(c, 'ecs', dict(ok=True, t=t+60, disk={}, raid=[], container=[], dns=[
                dict(domain='a.test', cert_ok=None, cert_days=None, web_err='连接超时'),
                dict(domain='other.test', cert_ok=True, cert_days=90),
            ]), cfg)
            assert set(active) == {expiry, invalid}
            assert c.execute("select count(*) from queue where title like '恢复%'").fetchone()[0] == 0
            observe.evaluate(c, 'ecs', dict(ok=False, t=t+120, dns=[
                dict(domain='a.test', cert_ok=True, cert_days=90),
                dict(domain='b.test', cert_ok=True, cert_days=90),
            ]), cfg)
            assert not active
            assert c.execute("select count(*) from queue where title like '恢复%'").fetchone()[0] == 2
        observe.c.close()


def test_heartbeat_change_does_not_resolve_offline_incident(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs'].update(limits={'offline_checks': 2}, schedule={
            'mode': 'scheduled', 'grace_before': 0, 'grace_after': 0,
            'windows': [{'days': [1], 'start': '23:00', 'end': '23:50'}],
        })
        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        t = int(_ts_shanghai(2026, 12, 28, 23, 0))
        with contextlib.closing(observe.db()) as c:
            c.execute('insert into heartbeats values(?,?,?,?)', ('ecs', t-120, '127.0.0.1', '{}'))
            for offset in (-120, -60, 60, 3001, 3061):
                observe.evaluate(c, 'ecs', dict(ok=False, t=t+offset), cfg)
                if offset >= -60:
                    assert observe.state['ecs']['active'] == ['Tailscale 或子网转发异常（公网心跳正常）']
            assert c.execute('select count(*) from queue').fetchone()[0] == 1
            assert c.execute("select count(*) from events where msg like '恢复%'").fetchone()[0] == 0
            observe.evaluate(c, 'ecs', dict(ok=True, t=t+3121, disk={}, raid=[], container=[]), cfg)
            assert not observe.state['ecs']['active']
            assert c.execute("select count(*) from queue where title like '恢复%'").fetchone()[0] == 1
        observe.c.close()


def test_equal_non_midnight_times_cover_selected_calendar_day():
    sched = dict(mode='scheduled', grace_before=0, grace_after=0,
                 windows=[dict(days=[1], start='09:00', end='09:00')])
    for day, hour, minute, expected in [(27, 23, 59, False), (28, 0, 0, True),
                                        (28, 23, 59, True), (29, 0, 0, False)]:
        assert sched_mod.evaluate_window(sched, _ts_shanghai(2026, 12, day, hour, minute))['active_off'] is expected


@pytest.mark.parametrize('legacy', [False, True])
def test_silence_cancels_pending_alert_only_for_its_device(monkeypatch, tmp_path, legacy):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        cfg['daily'] = False
        monkeypatch.setattr(observe, 'config', lambda: cfg)
        now = int(_ts_shanghai(2026, 12, 28, 22, 59))
        monkeypatch.setattr(observe.time, 'time', lambda: now)
        dev = observe.devices['ecs']
        dev.update(limits={'offline_checks': 1}, schedule=dict(mode='scheduled',
            grace_before=0, clear_active_on_window=True,
            windows=[dict(days=[1], start='23:00', end='07:00')]))
        observe.devices['other'] = dict(dev, id='other', schedule=sched_mod.default_schedule())

        def fail(*args):
            raise TimeoutError()

        monkeypatch.setattr(observe, 'send', fail)
        observe.tick([('ecs', dict(ok=False, t=now)), ('other', dict(ok=False, t=now-int(legacy)))])
        with contextlib.closing(observe.db()) as c:
            if legacy:
                observe.state['ecs'].pop('alert_mail')
            c.execute("insert into queue(t,title,body) values(?, '证书续期', 'renew')", (now,))
            c.commit()
        sent = []
        monkeypatch.setattr(observe, 'send', lambda _, title, body: sent.append(title))
        now += 60
        observe.tick([])
        assert not observe.state['ecs']['active']
        assert observe.state['other']['active'] == ['采集失败']
        assert sent == ['告警 · '+dev['name']+' · 采集失败', '证书续期']
        with contextlib.closing(observe.db()) as c:
            assert c.execute('select count(*) from queue').fetchone()[0] == 0
        observe.c.close()


def test_pending_offline_count_survives_heartbeat_timeout(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs']['limits'] = {'offline_checks': 3}
        t = int(_ts_shanghai(2026, 12, 28, 12, 0))
        with contextlib.closing(observe.db()) as c:
            c.execute('insert into heartbeats values(?,?,?,?)', ('ecs', t-100, '127.0.0.1', '{}'))
            for offset in (0, 60, 120):
                observe.evaluate(c, 'ecs', dict(ok=False, t=t+offset), observe.config())
                assert bool(observe.state['ecs']['active']) == (offset == 120)
            assert '公网心跳超时' in observe.state['ecs']['active'][0]
        observe.c.close()


def test_dns_and_web_diagnosis_changes_preserve_incidents(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs']['limits'] = {'offline_checks': 2}
        t = int(_ts_shanghai(2026, 12, 28, 12, 0))
        with contextlib.closing(observe.db()) as c:
            def check(offset, error, web_err):
                sample = dict(ok=True, t=t+offset, disk={}, raid=[], container=[],
                              dns=[dict(domain='a.test', error=error, web_err=web_err)])
                observe.evaluate(c, 'ecs', sample, observe.config())

            check(0, 'NXDOMAIN', '连接失败')
            check(60, '查询失败', '连接超时')
            active = set(observe.state['ecs']['active'])
            assert active == {'DDNS a.test 查询失败', 'Web 不可达 a.test 连接超时'}
            check(120, 'NXDOMAIN', 'HTTP 500')
            assert set(observe.state['ecs']['active']) == active
            assert c.execute('select count(*) from events').fetchone()[0] == 2
            check(180, '', 'HTTP 500')
            assert observe.state['ecs']['active'] == ['Web 不可达 a.test 连接超时']
            check(240, '', '')
            assert not observe.state['ecs']['active']
            assert c.execute("select count(*) from events where msg like '恢复%'").fetchone()[0] == 2
        observe.c.close()


def test_silent_failure_retains_latest_dns_without_failed_sample(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        observe.devices['ecs']['schedule'] = dict(mode='on_demand')
        t = int(observe.time.time())
        dns = [dict(domain='box.test', proto='https', cert_ok=True, cert_days=1, values=[])]
        monkeypatch.setitem(observe.ddns.records, 'ecs', {'box.test': ['box', 'https', 443]})
        observe.tick([('ecs', dict(ok=False, t=t, dns=dns))])
        with contextlib.closing(observe.db()) as c:
            assert c.execute("select count(*) from samples where k='ecs'").fetchone()[0] == 0
            observe.state['ecs'] = json.loads(c.execute("select data from state where k='ecs'").fetchone()[0])
        status = json.loads(observe.api())['data']['ecs']
        assert not status['ok'] and status['dns'] == dns
        assert status['active'] == ['证书即将到期 box.test']
        observe.tick([('ecs', dict(ok=True, t=t+60, disk={}, raid=[], container=[]))])
        assert 'silent_dns' not in observe.state['ecs']
        observe.c.close()


def test_upgrade_and_restart_with_renewal_writer(tmp_path):
    env = dict(os.environ, OBSERVE_DATA_DIR=str(tmp_path), OBSERVE_DDNS_RECORDS='{}', OBSERVE_LINKS='{}')
    db_path = tmp_path / 'metrics.db'
    key = '证书异常 old.test'
    title = '告警 · 本机 · ' + key
    with contextlib.closing(sqlite3.connect(db_path)) as c:
        c.executescript("""
            create table queue(t integer,title text,body text);
            create table events(t integer,k text,msg text);
            create table state(k text primary key,data text);
        """)
        c.execute("insert into events values (1,'ecs',?)", (title,))
        c.execute("insert into queue values(1,?,'msg')", (title,))
        c.execute("insert into state values ('ecs',?)", (json.dumps(dict(active=[key], counts={key: 1})),))
        c.commit()
    for _ in range(2):
        subprocess.run([sys.executable, '-B', str(ROOT/'platform/backend/renew-alert.py')], env=env, check=True)
        subprocess.run([sys.executable, '-B', '-c', 'import sys;sys.path.insert(0,sys.argv[1]);import observe',
                        COLLECTOR_DIR], env=env, check=True)
    with contextlib.closing(sqlite3.connect(db_path)) as c:
        assert c.execute('select title from queue').fetchall() == [('Observe HTTPS 证书续签检查失败',)]
        assert c.execute("select count(*) from events where msg like '停止监控%'").fetchone()[0] == 1
        assert c.execute('pragma integrity_check').fetchone()[0] == 'ok'


def test_queue_upgrade_vacuum_and_repeated_incidents(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        with contextlib.closing(sqlite3.connect('metrics.db')) as old:
            old.executescript("""
                create table queue(t integer,title text,body text);
                create table queued_alerts(mail_id integer primary key,k text,alert text);
                create trigger forget_queued_alert after delete on queue
                begin delete from queued_alerts where mail_id=old.rowid; end;
                insert into queue values(1,'sent','');
                insert into queue values(2,'renew','body');
                delete from queue where t=1;
            """)
        import observe

        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        dev = observe.devices['ecs']
        dev['limits'] = {'offline_checks': 1}
        t = int(observe.time.time())
        with contextlib.closing(observe.db()) as c:
            assert c.execute('select mail_id,title,body from queue').fetchall() == [(2, 'renew', 'body')]
            for i, ok in enumerate([False, True, False]):
                observe.evaluate(c, 'ecs', dict(ok=ok, t=t+i, disk={}, raid=[], container=[]), cfg)
            c.commit()
            c.execute('vacuum')
            observe._init_queue(c)
            dev['schedule'] = dict(mode='on_demand', clear_active_on_window=True)
            observe._apply_window_silence(c, 'ecs', sched_mod.evaluate_window(dev), t+3)
            assert c.execute('select t from queue order by mail_id').fetchall() == [(2,), (t,), (t+1,)]
            dev['schedule'] = sched_mod.default_schedule()
            observe.evaluate(c, 'ecs', dict(ok=False, t=t+4), cfg)
            c.execute('delete from queue')
            c.execute("insert into queue(t,title,body) values(?, 'renew', '')", (t+5,))
            dev['schedule'] = dict(mode='on_demand', clear_active_on_window=True)
            observe._apply_window_silence(c, 'ecs', sched_mod.evaluate_window(dev), t+6)
            assert c.execute('select title from queue').fetchall() == [('renew',)]
        observe.c.close()


def test_loss_does_not_confirm_latency_recovery(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        monkeypatch.setitem(observe.labels, 'l1', '主链路')
        dev = observe.devices['ecs']
        dev['limits'] = {'high_checks': 1}
        with contextlib.closing(observe.db()) as c:
            for i, measurement in enumerate(([4, 4, 500], [4, 0, 0], [4, 0, 0], [4, 4, 10])):
                dev['schedule'] = dict(mode='on_demand' if i == 1 else 'always_on')
                sample = dict(ok=True, t=100+i, disk={}, raid=[], container=[], links={'l1': measurement})
                observe.evaluate(c, 'ecs', sample, observe.config())
                assert ('主链路 延迟过高' in observe.state['ecs']['active']) == (i < 3)
            assert c.execute("select t from events where msg like '恢复%延迟过高'").fetchall() == [(103,)]
        observe.c.close()


def test_daily_report_uses_silent_certificate_result(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        monkeypatch.setitem(observe.ddns.records, 'ecs', {'a.test': ['A', 'https', 443]})
        observe.devices['ecs']['schedule'] = dict(mode='on_demand')
        t = int(observe.time.time())
        for ok, days in [(True, 90), (False, 1)]:
            dns = [dict(domain='a.test', proto='https', cert_ok=True, cert_days=days)]
            observe.tick([('ecs', dict(ok=ok, t=t-int(ok), disk={}, raid=[], container=[], dns=dns))])
        with contextlib.closing(observe.db()) as c:
            report = observe.report(c, observe.time.strftime('%Y-%m-%d'))
            assert '最短剩余 1 天' in report
            assert c.execute("select count(*) from samples where k='ecs'").fetchone()[0] == 1
        observe.c.close()


def test_domain_removal_closes_only_retired_checks(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe

        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        observe.devices['ecs']['limits'] = {'offline_checks': 1}
        dns = [dict(domain=domain, error='NXDOMAIN', web_err='连接失败', cert_ok=False)
               for domain in ('old.test', 'keep.test', 'http.test')]
        with contextlib.closing(observe.db()) as c:
            observe.evaluate(c, 'ecs', dict(ok=True, t=100, dns=dns, disk={}, raid=[], container=[]), cfg)
            monkeypatch.setitem(observe.ddns.records, 'ecs', {
                'keep.test': ['keep', 'https', 443], 'http.test': ['http', 'http', 80]})
            c.execute("insert into samples values(100,'ecs',?)", (json.dumps(dict(t=100, ok=True,
                dns=[dict(item, proto='https') for item in dns])),))
            observe._reconcile_checks(c, 101)
            observe._reconcile_checks(c, 102)
            assert [x['domain'] for x in observe._latest_sample(c, 'ecs')['dns']] == ['keep.test']
            saved = json.loads(c.execute("select data from state where k='ecs'").fetchone()[0])
            assert len(saved['active']) == 5
            assert not any('old.test' in key for key in saved['active'] + list(saved['counts']))
            assert '证书异常 http.test' not in saved['active']
            assert '证书异常 keep.test' in saved['active']
            assert c.execute("select count(*) from events where msg like '停止监控%'").fetchone()[0] == 4
            assert c.execute("select count(*) from queue").fetchone()[0] == 5
            assert not c.execute("select 1 from queue where title like '恢复%'").fetchone()
        observe.c.close()


def test_endpoints_snapshot_exposes_scheduled_off():
    if BACKEND_DIR not in sys.path:
        sys.path.insert(0, BACKEND_DIR)
    import endpoints
    import time
    now = int(time.time())
    snap = endpoints.snapshot(
        {
            'data': {
                'nas1': {'ok': False, 'enabled': True, 't': 100, 'scheduled_off': True},
                'probe1': {'ok': True, 'enabled': True, 't': now - 200, 'interval': 60, 'effective_interval': 300, 'scheduled_off': False},
            },
            'links': {},
        },
        None,
    )
    assert 'scheduled_off' in endpoints.FIELDS['devices']
    by_id = {item['id']: item for item in snap['devices']}
    assert by_id['nas1']['scheduled_off'] is True
    assert by_id['nas1']['online'] is False
    assert by_id['probe1']['missing'] is False
    assert by_id['probe1']['online'] is True


def test_collector_index_contains_schedule_ui():
    index_html = (ROOT / 'collector' / 'index.html').read_text(encoding='utf-8')
    for token in ('schedDefault', 'syncSchedUI', 'deviceTag', 'clear_active_on_window', 'effective_interval'):
        assert token in index_html


def test_built_frontend_contains_schedule_ui():
    monitor_path = ROOT / 'platform' / 'frontend' / 'dist' / 'monitor.js'
    if not monitor_path.is_file():
        pytest.skip('frontend dist/monitor.js not built in clean checkout')
    monitor_js = monitor_path.read_text(encoding='utf-8')
    for token in ('schedDefault', 'syncSchedUI', 'deviceTag', 'clear_active_on_window', 'effective_interval'):
        assert token in monitor_js


def test_grace_is_elapsed_time_across_spring_forward():
    tz = sched_mod.resolve_tz('America/New_York')
    schedule = sched_mod.validate_schedule(dict(
        mode='scheduled', timezone='America/New_York', grace_before=0, grace_after=30,
        windows=[dict(days=[7], start='01:00', end='01:50')]))
    stamp = datetime(2026, 3, 8, 3, 10, tzinfo=tz).timestamp()
    assert sched_mod.evaluate_window(schedule, stamp)['in_grace']
    assert not sched_mod.evaluate_window(schedule, stamp + 1200)['active_off']


def test_purge_discards_inflight_sample_and_heartbeat(monkeypatch, tmp_path):
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet
        item = dict(fleet.devices['ecs'], id='old', archived=True, legacy=False)
        fleet.save(item)
        observe.state['old'] = {}
        with contextlib.closing(observe.db()) as c, c:
            c.execute("insert into heartbeats values('old',1,'127.0.0.1','{}')")
        fleet.change(dict(op='purge',id='old'), observe.read)
        observe.tick([('old', {'ok':False, 't':1}, item)])
        assert 'old' not in observe.state
        with contextlib.closing(observe.db()) as c:
            for table in ('heartbeats','samples','state','devices'):
                assert not c.execute(f"select 1 from {table} where k='old'" if table!='devices'
                                     else "select 1 from devices where id='old'").fetchone()


def test_smtp_delivery_releases_fleet_lock(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import observe, fleet
        entered, resume = Event(), Event()
        cfg = observe.config()
        cfg['smtp']['enabled'] = True
        monkeypatch.setattr(observe, 'config', lambda: cfg)
        def slow_send(*args):
            entered.set()
            resume.wait(5)
        monkeypatch.setattr(observe, 'send', slow_send)
        with contextlib.closing(observe.db()) as c, c:
            c.execute("insert into queue(t,title,body) values(1,'title','body')")
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(observe.tick, [])
            try:
                assert entered.wait(3)
                assert fleet.lock.acquire(timeout=1)
                fleet.lock.release()
            finally:
                resume.set()
            result.result(timeout=3)


def test_fleet_dns_does_not_hold_lock_or_overwrite_edits(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    tmp = _load_fresh_collector(monkeypatch, tmp_path)
    with contextlib.chdir(tmp):
        import fleet
        started, resume = Event(), Event()
        item = dict(id='remote', host='example.org', port=22, user='obs', name='old',
                    group='test', interval=60, limits={}, enabled=True, archived=False)
        monkeypatch.setitem(fleet.devices, 'remote', item)
        def resolve(host, port):
            started.set()
            assert resume.wait(5)
        monkeypatch.setattr(fleet, 'resolve_target', resolve)
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(fleet.change, dict(item, op='save', name='new'), None)
            try:
                assert started.wait(3)
                assert fleet.lock.acquire(timeout=1)
                try:
                    fleet.devices['remote'] = dict(item, enabled=False)
                finally:
                    fleet.lock.release()
            finally:
                resume.set()
            with pytest.raises(ValueError, match='已更新'):
                pending.result(timeout=3)
        assert fleet.devices['remote']['enabled'] is False
        assert fleet.devices['remote']['name'] == 'old'
