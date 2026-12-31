import contextlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'platform' / 'backend'))


def test_scenario():
    subprocess.run([sys.executable, __file__], check=True)


class FakeResp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.ok = 200 <= status_code < 300
        self.text = json.dumps(body, ensure_ascii=False) if isinstance(body, (dict, list)) else str(body)

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError('not json')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
        os.environ['CREDENTIALS_DIRECTORY'] = tmp
        Path('observe').write_text('sample')

        import server
        import ai_assist

        server.app.testing = True
        c = server.app.test_client()
        c.environ_base['HTTP_X_OBSERVE_GATEWAY']='private'
        h = {'Origin': 'http://127.0.0.1:13020'}

        # Auth required
        assert c.get('/api/ai/config').status_code == 401
        h['X-Session'] = c.post('/api/login', json={'password': 'sample'}, headers=h).json['token']

        # Create a sample client in project 1 for api_route & mcp_instance tests
        assert c.post('/api/action', json=dict(op='client', id=1, name='ha-app', status=True), headers=h).status_code == 200

        # 1. Verify provider metadata & MiMo console URL
        cfg0 = c.get('/api/ai/config', headers=h).json
        assert cfg0['ready'] is False
        assert cfg0['providers']['deepseek']['key_url'] == 'https://platform.deepseek.com/api_keys'
        assert cfg0['providers']['mimo']['key_url'] == 'https://mimo.mi.com/platform/console/api-keys'
        assert cfg0['providers']['openai']['supports_chatgpt_oauth'] is True

        # 2. Legacy v1 -> v2 lossless migration test
        with server.app.app_context():
            server.put(ai_assist.CONFIG_KEY, json.dumps({
                'active_provider': 'deepseek',
                'profiles': {
                    'deepseek': {
                        'base_url': 'https://api.deepseek.com/v1',
                        'model': 'deepseek-v4-pro',
                        'protocol': 'chat',
                        'reasoning_effort': 'high',
                        'auth_mode': 'api_key',
                        'api_key': 'sk-legacy-migrated-1111',
                    }
                }
            }))
        migrated = c.get('/api/ai/config', headers=h).json
        assert migrated['version'] == 2 and migrated['ready'] is True
        assert len(migrated['configs']) == 1
        assert migrated['configs'][0]['id'] == 'cfg_deepseek'
        assert migrated['configs'][0]['key_mask'].endswith('1111')

        # SSRF validation
        assert c.post('/api/ai/config', json=dict(op='save', provider='openai', base_url='http://169.254.169.254/v1'), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(op='save', provider='openai', base_url='http://evil.example.com/v1'), headers=h).status_code == 400
        os.environ['OBSERVE_LOCAL_AI_URLS'] = 'http://127.0.0.1:11434/v1'
        r_local = c.post('/api/ai/config', json=dict(op='save', name='本机 Ollama', provider='openai', base_url='http://127.0.0.1:11434/v1', model='qwen3'), headers=h)
        assert r_local.status_code == 200
        local_id = r_local.json['saved_id']

        # ChatGPT OAuth reservation returns 501 when invoked
        r_oauth_cfg = c.post('/api/ai/config', json=dict(
            op='save', name='ChatGPT 订阅', provider='openai',
            base_url='https://api.openai.com/v1', model='gpt-5',
            auth_mode='chatgpt_oauth', set_active=True,
        ), headers=h)
        assert r_oauth_cfg.status_code == 200
        oauth_id = r_oauth_cfg.json['saved_id']
        assert c.post('/api/ai/generate', json=dict(scene='device_limits', prompt='温度 80 度'), headers=h).status_code == 501

        # 3. Multi-profile CRUD: add DeepSeek + MiMo, switch active, preserve key on blank update, delete
        r_ds = c.post('/api/ai/config', json=dict(
            op='save', name='DeepSeek 主力', provider='deepseek',
            base_url='https://api.deepseek.com/v1', model='deepseek-v4-pro',
            protocol='chat', reasoning_effort='medium', api_key='sk-deepseek-secret-9999',
            set_active=True,
        ), headers=h)
        assert r_ds.status_code == 200
        ds_id = r_ds.json['saved_id']
        assert r_ds.json['active_id'] == ds_id

        with patch.object(ai_assist, '_request') as upstream:
            for endpoint in ('models', 'test', 'config'):
                for change in (dict(provider='openai'), dict(base_url='https://other.example.org/v1')):
                    payload = dict(op='save', id=ds_id, model='demo', **change)
                    r = c.post('/api/ai/' + endpoint, json=payload, headers=h)
                    assert r.status_code == 400
            upstream.assert_not_called()
        with patch.dict(os.environ, OBSERVE_SECURITY_PROFILE='personal'):
            payload = dict(id=ds_id, base_url='https://other.example.org/v1')
            with patch.object(ai_assist, '_request', return_value=FakeResp(200, {'data': []})) as upstream:
                assert c.post('/api/ai/models', json=payload, headers=h).status_code == 400
                payload['reuse_for']=['deepseek','https://api.deepseek.com/v1','deepseek',payload['base_url']]
                c.post('/api/ai/models', json=payload, headers=h)
                assert upstream.call_args.kwargs['headers']['Authorization'].endswith('9999')
        # Update DeepSeek without api_key -> preserves existing key
        r_ds2 = c.post('/api/ai/config', json=dict(
            op='save', id=ds_id, name='DeepSeek 主力', provider='deepseek',
            base_url='https://api.deepseek.com/v1', model='deepseek-flash',
            protocol='chat', reasoning_effort='medium',
        ), headers=h)
        assert r_ds2.status_code == 200
        ds_item = next(x for x in r_ds2.json['configs'] if x['id'] == ds_id)
        assert ds_item['has_key'] is True and ds_item['key_mask'].endswith('9999')

        r_mimo = c.post('/api/ai/config', json=dict(
            op='save', name='MiMo 深度思考', provider='mimo',
            base_url='https://api.xiaomimimo.com/v1', model='mimo-v2.6-pro',
            protocol='responses', reasoning_effort='high', api_key='tp-mimo-key-123456',
            set_active=False,
        ), headers=h)
        assert r_mimo.status_code == 200
        mimo_id = r_mimo.json['saved_id']
        # Active should still be DeepSeek
        assert r_mimo.json['active_id'] == ds_id

        # Delete unused local & oauth & migrated configs so only ds_id & mimo_id remain
        for rm_id in (local_id, oauth_id, 'cfg_deepseek'):
            assert c.post('/api/ai/config', json=dict(op='delete', id=rm_id), headers=h).status_code == 200
        cfg_now = c.get('/api/ai/config', headers=h).json
        assert len(cfg_now['configs']) == 2

        # 4. Model auto-fetch & filtering
        mixed_models = {
            'data': [
                {'id': 'deepseek-flash'}, {'id': 'deepseek-v4-pro'}, {'id': 'mimo-v2.6-pro'},
                {'id': 'tts-1-hd'}, {'id': 'gpt-4o-mini-tts'}, {'id': 'whisper-1'},
                {'id': 'paraformer-asr-v2'}, {'id': 'qwen-audio-turbo'}, {'id': 'text-embedding-3-large'},
                {'id': 'bge-reranker-large'}, {'id': 'dall-e-3'}, {'id': 'gpt-image-1'},
                {'id': 'sora-2'}, {'id': 'omni-moderation-latest'}, {'id': 'davinci-002'},
            ]
        }
        with patch.object(ai_assist, '_request', return_value=FakeResp(200, mixed_models)):
            r_mod = c.post('/api/ai/models', json=dict(id=ds_id), headers=h)
            assert r_mod.status_code == 200
            assert r_mod.json['models'] == ['deepseek-flash', 'deepseek-v4-pro', 'mimo-v2.6-pro']
            assert r_mod.json['excluded'] == 12

        # 5. Connection test endpoint (/api/ai/test): success (green) & failure (red)
        with patch.object(ai_assist, '_request', return_value=FakeResp(200, {'choices': [{'message': {'content': 'OK'}}]})):
            rt_ok = c.post('/api/ai/test', json=dict(id=ds_id), headers=h)
            assert rt_ok.status_code == 200 and rt_ok.json['ok'] is True
            ds_health = next(x for x in rt_ok.json['config']['configs'] if x['id'] == ds_id)['health']
            assert ds_health['status'] == 'ok' and ds_health['last_checked'] > 0

        with patch.object(ai_assist, '_request', return_value=FakeResp(401, {'error': {'message': 'Invalid API key'}})):
            rt_fail = c.post('/api/ai/test', json=dict(id=mimo_id), headers=h)
            assert rt_fail.status_code == 200 and rt_fail.json['ok'] is False
            assert '401' in rt_fail.json['error']
            mimo_health = next(x for x in rt_fail.json['config']['configs'] if x['id'] == mimo_id)['health']
            assert mimo_health['status'] == 'error'

        # Verify homepage todo summary surfaces unhealthy model
        home_data = c.get('/api/home?p=0', headers=h).json
        assert len(home_data['ai']['unhealthy']) == 1
        assert home_data['ai']['unhealthy'][0]['id'] == mimo_id
        assert home_data['ai']['unhealthy'][0]['is_active'] is False

        # 6. Dual-mode scheduled checks: uncapped interval (>1440 min, e.g. 7 days = 10080) & daily_time + email dedupe
        r_mon_iv = c.post('/api/ai/config', json=dict(
            op='save_monitor',
            monitor=dict(
                enabled=True,
                schedule_mode='interval',
                interval_minutes=10080,  # 7 days (> 1440 cap removed)
                daily_times=['08:00', '20:30'],
                timezone='Asia/Shanghai',
                scope='all',
                notify_home=True,
                notify_email=True,
            ),
        ), headers=h)
        assert r_mon_iv.status_code == 200
        assert r_mon_iv.json['monitor']['interval_minutes'] == 10080

        # Switch to daily_time mode
        r_mon_dt = c.post('/api/ai/config', json=dict(
            op='save_monitor',
            monitor=dict(
                enabled=True,
                schedule_mode='daily_time',
                interval_minutes=10080,
                daily_times=['08:00', '20:30'],
                timezone='Asia/Shanghai',
                scope='active',
                notify_home=True,
                notify_email=True,
            ),
        ), headers=h)
        assert r_mon_dt.status_code == 200 and r_mon_dt.json['monitor']['schedule_mode'] == 'daily_time'

        sent_emails = []

        def fake_email(subj, body):
            sent_emails.append((subj, body))
            return True

        # 2026-12-30 08:00:10 Asia/Shanghai
        t_0800 = int(datetime(2026, 12, 30, 8, 0, 10, tzinfo=timezone(timedelta(hours=8))).timestamp())
        t_0801 = int(datetime(2026, 12, 30, 8, 1, 10, tzinfo=timezone(timedelta(hours=8))).timestamp())
        t_2030 = int(datetime(2026, 12, 30, 20, 30, 5, tzinfo=timezone(timedelta(hours=8))).timestamp())

        with server.app.app_context(), \
             patch.object(ai_assist, '_send_ai_alert_email', side_effect=fake_email), \
             patch.object(ai_assist, '_request', return_value=FakeResp(503, {'error': {'message': 'overloaded'}})):
            # Non-matching minute -> does not run
            assert ai_assist.run_scheduled_checks(force=False, now_ts=t_0801) == []
            # Matching 08:00 -> runs once and sends 1 failure alert email
            res1 = ai_assist.run_scheduled_checks(force=False, now_ts=t_0800)
            assert len(res1) == 1 and res1[0]['ok'] is False
            assert len(sent_emails) == 1 and '不可用' in sent_emails[0][0]
            # Same 08:00 slot -> deduplicated, does not re-run
            assert ai_assist.run_scheduled_checks(force=False, now_ts=t_0800 + 20) == []
            # Next slot 20:30 still failing -> runs check, but does NOT spam email again
            res2 = ai_assist.run_scheduled_checks(force=False, now_ts=t_2030)
            assert len(res2) == 1 and res2[0]['ok'] is False
            assert len(sent_emails) == 1

        # Recovery on next day 08:00 -> sends 1 recovery email
        t_next_0800 = int(datetime(2026, 12, 31, 8, 0, 5, tzinfo=timezone(timedelta(hours=8))).timestamp())
        with server.app.app_context(), \
             patch.object(ai_assist, '_send_ai_alert_email', side_effect=fake_email), \
             patch.object(ai_assist, '_request', return_value=FakeResp(200, {'choices': [{'message': {'content': 'OK'}}]})):
            res3 = ai_assist.run_scheduled_checks(force=False, now_ts=t_next_0800)
            assert len(res3) == 1 and res3[0]['ok'] is True
            assert len(sent_emails) == 2 and '恢复' in sent_emails[1][0]

        # 7. DeepSeek & MiMo generation with explicit config_id override
        captured = {}

        def fake_post_ds(url, headers=None, json=None, **kwargs):
            captured['url'] = url
            captured['payload'] = json
            return FakeResp(200, {
                'choices': [{
                    'message': {
                        'role': 'assistant',
                        'reasoning_content': '分析工作日跨午夜规则。',
                        'content': '{"summary":"已生成工作日夜间关机策略","draft":{"mode":"scheduled","timezone":"Asia/Shanghai","windows":[{"days":[1,2,3,4,5],"start":"23:30","end":"07:00","label":"工作日夜间"}],"grace_before":5,"grace_after":10,"window_action":"skip","probe_interval":300,"clear_active_on_window":false,"suppress":{"offline":true,"heartbeat":true,"ddns":true,"links":true,"home_todo":true}}}',
                    }
                }],
                'usage': {'total_tokens': 320},
            })

        with patch.object(ai_assist, '_request', side_effect=fake_post_ds):
            r_gen = c.post('/api/ai/generate', json=dict(
                scene='device_schedule',
                prompt='工作日晚上 11 点半到早上 7 点关机',
                context={'device_name': 'nas'},
                history=[
                    {'role': 'user', 'content': '帮我配开关机'},
                    {'role': 'assistant', 'content': '{"summary":"ok"}', 'reasoning_content': 'STRIP_ME'},
                ],
            ), headers=h)
            assert r_gen.status_code == 200
            assert captured['payload']['thinking'] == {'type': 'enabled'}
            assert captured['payload']['reasoning_effort'] == 'high'
            assert all('reasoning_content' not in m for m in captured['payload']['messages'])
            assert r_gen.json['reasoning'] == '分析工作日跨午夜规则。'

        # Invoke non-active MiMo config explicitly via config_id
        def fake_post_mimo(url, headers=None, json=None, **kwargs):
            captured['url'] = url
            captured['payload'] = json
            return FakeResp(200, {
                'output': [
                    {'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': 'MiMo 思考链'}]},
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': '{"summary":"每30分钟检查ecs磁盘","draft":{"name":"磁盘巡检","config":{"mode":"timer","minutes":30,"steps":[{"kind":"check","node":"ecs","action":"disk","field":1},{"kind":"notify","text":"已用 {x}"}],"grants":{}}}}'}]},
                ],
            })

        with patch.object(ai_assist, '_request', side_effect=fake_post_mimo):
            r_wf = c.post('/api/ai/generate', json=dict(
                scene='workflow', prompt='每30分钟查ecs磁盘并通知', context={'p': 1}, config_id=mimo_id,
            ), headers=h)
            assert r_wf.status_code == 200
            assert captured['url'] == 'https://api.xiaomimimo.com/v1/responses'
            assert captured['payload']['reasoning'] == {'effort': 'high'}
            assert r_wf.json['reasoning'] == 'MiMo 思考链'

        # 8. Clear key & activate switch
        assert c.post('/api/ai/config', json=dict(op='activate', id=mimo_id), headers=h).json['active_id'] == mimo_id
        r_clr = c.post('/api/ai/config', json=dict(op='clear_key', id=mimo_id), headers=h)
        assert r_clr.status_code == 200
        assert next(x for x in r_clr.json['configs'] if x['id'] == mimo_id)['has_key'] is False

        # 9. Additional edge-case coverage:
        # 9a. save_monitor validation boundaries
        assert c.post('/api/ai/config', json=dict(op='save_monitor', monitor=dict(enabled=True, schedule_mode='interval', interval_minutes=4)), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(op='save_monitor', monitor=dict(enabled=True, schedule_mode='interval', interval_minutes=600000)), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(op='save_monitor', monitor=dict(enabled=True, schedule_mode='daily_time', daily_times=['25:00'])), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(op='save_monitor', monitor=dict(enabled=True, schedule_mode='daily_time', daily_times=[])), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(op='save_monitor', monitor=dict(enabled=True, schedule_mode='daily_time', daily_times=['09:00'], timezone='Mars/Olympus')), headers=h).status_code == 400

        # 9b. Uncapped interval mode (>1440 min, e.g. 7 days = 10080 min) real run_scheduled_checks trigger check
        assert c.post('/api/ai/config', json=dict(op='activate', id=ds_id), headers=h).status_code == 200
        assert c.post('/api/ai/config', json=dict(
            op='save_monitor',
            monitor=dict(enabled=True, schedule_mode='interval', interval_minutes=10080, scope='active', notify_home=True, notify_email=False),
        ), headers=h).status_code == 200
        with server.app.app_context(), patch.object(ai_assist, '_request', return_value=FakeResp(200, {'choices': [{'message': {'content': 'OK'}}]})):
            # Last check was at t_next_0800; 6 days later -> not due yet
            assert ai_assist.run_scheduled_checks(force=False, now_ts=t_next_0800 + 6 * 86400) == []
            # 7 days later (10080 minutes) -> due and runs
            res_iv = ai_assist.run_scheduled_checks(force=False, now_ts=t_next_0800 + 7 * 86400)
            assert len(res_iv) == 1 and res_iv[0]['ok'] is True

        # 9c. Ad-hoc form test (Responses API) does not pollute saved health, and run_all batch check works
        resp_captured = {}

        def fake_test_responses(url, headers=None, json=None, **kwargs):
            resp_captured['url'] = url
            resp_captured['payload'] = json
            return FakeResp(200, {'id': 'resp_1', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'OK'}]}]})

        with patch.object(ai_assist, '_request', side_effect=fake_test_responses):
            rt_adhoc = c.post('/api/ai/test', json=dict(
                provider='openai', base_url='https://api.openai.com/v1',
                model='gpt-5', protocol='responses', api_key='sk-temp-only',
            ), headers=h)
            assert rt_adhoc.status_code == 200 and rt_adhoc.json['ok'] is True
            assert resp_captured['url'] == 'https://api.openai.com/v1/responses'
            assert resp_captured['payload']['max_output_tokens'] == 32
            assert 'config' not in rt_adhoc.json

        with patch.object(ai_assist, '_request', return_value=FakeResp(200, {'choices': [{'message': {'content': 'OK'}}]})):
            rt_all = c.post('/api/ai/test', json=dict(op='run_all'), headers=h)
            assert rt_all.status_code == 200 and len(rt_all.json['results']) == 1

        # A monitor response must not revert edits made while the request was in flight.
        def edit_during_probe(profile):
            current = ai_assist._load_raw_config()
            ai_assist._find_config(current, profile['id'])['name'] = 'edited during check'
            ai_assist._save_raw_config(current)
            return True, 20, ''
        with server.app.app_context(), patch.object(ai_assist, 'test_profile_connection', side_effect=edit_during_probe):
            assert ai_assist.run_scheduled_checks(force=True)
            assert ai_assist._find_config(ai_assist._load_raw_config(), ds_id)['name'] == 'edited during check'

        # 9d. Deleting active config falls back active_id to remaining config
        r_del_active = c.post('/api/ai/config', json=dict(op='delete', id=ds_id), headers=h)
        assert r_del_active.status_code == 200
        assert r_del_active.json['active_id'] == mimo_id

        # 9e. Step-up protects config, test and model discovery
        with server.app.app_context():
            server.put('policyprivate', json.dumps(dict(hours=8, days=0, methods=['email'], step=True)))
            server.put('recent' + server.digest(h['X-Session']), '0')
        assert c.post('/api/ai/config', json=dict(op='activate', id=mimo_id), headers=h).status_code == 428
        for endpoint in ('test', 'models'):
            assert c.post('/api/ai/' + endpoint, json=dict(id=mimo_id), headers=h).status_code == 428
