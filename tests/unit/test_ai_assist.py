import contextlib
import json
import os
import subprocess
import sys
import tempfile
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
        h = {'Origin': 'http://127.0.0.1:13020'}

        # Auth required
        assert c.get('/api/ai/config').status_code == 401
        h['X-Session'] = c.post('/api/login', json={'password': 'sample'}, headers=h).json['token']

        # Create a sample client in project 1 for api_route & mcp_instance tests
        assert c.post('/api/action', json=dict(op='client', id=1, name='ha-app', status=True), headers=h).status_code == 200

        # 1. Initial config & provider presets with console key URLs
        cfg0 = c.get('/api/ai/config', headers=h).json
        assert cfg0['ready'] is False
        assert cfg0['providers']['deepseek']['key_url'] == 'https://platform.deepseek.com/api_keys'
        assert cfg0['providers']['mimo']['key_url'] == 'https://platform.xiaomimimo.com'
        assert cfg0['providers']['openai']['supports_chatgpt_oauth'] is True

        # SSRF validation
        assert c.post('/api/ai/config', json=dict(provider='openai', base_url='http://169.254.169.254/v1'), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(provider='openai', base_url='http://evil.example.com/v1'), headers=h).status_code == 400
        assert c.post('/api/ai/config', json=dict(provider='openai', base_url='http://127.0.0.1:11434/v1', model='qwen3'), headers=h).status_code == 200

        # ChatGPT OAuth reservation returns 501 when attempting to invoke
        assert c.post('/api/ai/config', json=dict(
            provider='openai',
            base_url='https://api.openai.com/v1',
            model='gpt-5',
            auth_mode='chatgpt_oauth',
        ), headers=h).status_code == 200
        r_oauth = c.post('/api/ai/generate', json=dict(scene='device_limits', prompt='温度 80 度'), headers=h)
        assert r_oauth.status_code == 501

        # Save DeepSeek config & verify API key masking + persistence on blank update + clear_key
        r_save = c.post('/api/ai/config', json=dict(
            provider='deepseek',
            base_url='https://api.deepseek.com/v1',
            model='deepseek-v4-pro',
            protocol='chat',
            reasoning_effort='medium',
            api_key='sk-deepseek-secret-9999',
        ), headers=h)
        assert r_save.status_code == 200
        d_save = r_save.json
        assert d_save['ready'] is True
        assert d_save['active_provider'] == 'deepseek'
        assert d_save['profiles']['deepseek']['has_key'] is True
        assert 'secret' not in d_save['profiles']['deepseek']['key_mask']
        assert d_save['profiles']['deepseek']['key_mask'].endswith('9999')

        # Updating without api_key preserves saved key
        r_save2 = c.post('/api/ai/config', json=dict(
            provider='deepseek',
            base_url='https://api.deepseek.com/v1',
            model='deepseek-flash',
            protocol='chat',
            reasoning_effort='medium',
        ), headers=h)
        assert r_save2.status_code == 200 and r_save2.json['profiles']['deepseek']['has_key'] is True

        # 2. Model auto-fetch & filtering (exclude TTS/ASR/Embedding/Image/Video/Moderation)
        mixed_models = {
            'data': [
                {'id': 'deepseek-flash'},
                {'id': 'deepseek-v4-pro'},
                {'id': 'mimo-v2.6-pro'},
                {'id': 'tts-1-hd'},
                {'id': 'gpt-4o-mini-tts'},
                {'id': 'whisper-1'},
                {'id': 'paraformer-asr-v2'},
                {'id': 'qwen-audio-turbo'},
                {'id': 'text-embedding-3-large'},
                {'id': 'bge-reranker-large'},
                {'id': 'dall-e-3'},
                {'id': 'gpt-image-1'},
                {'id': 'sora-2'},
                {'id': 'omni-moderation-latest'},
                {'id': 'davinci-002'},
            ]
        }
        with patch.object(ai_assist.requests, 'get', return_value=FakeResp(200, mixed_models)) as m_get:
            r_mod = c.post('/api/ai/models', json=dict(provider='deepseek'), headers=h)
            assert r_mod.status_code == 200
            dm = r_mod.json
            assert dm['models'] == ['deepseek-flash', 'deepseek-v4-pro', 'mimo-v2.6-pro']
            assert dm['total'] == 15 and dm['excluded'] == 12
            assert m_get.call_args[0][0] == 'https://api.deepseek.com/v1/models'

        # Security: changing base_url in /api/ai/models must NOT forward the saved API key
        with patch.object(ai_assist.requests, 'get') as m_leak:
            r_leak = c.post('/api/ai/models', json=dict(
                provider='deepseek',
                base_url='https://attacker.example.com/v1',
            ), headers=h)
            assert r_leak.status_code == 400
            m_leak.assert_not_called()

        # OpenAI Responses API payload: default effort must NOT send reasoning (prevents 400 on non-reasoning models)
        p_default = ai_assist.build_responses_payload('openai', 'gpt-4o', 'default', 'sys', [{'role': 'user', 'content': 'hi'}])
        assert 'reasoning' not in p_default
        p_med = ai_assist.build_responses_payload('openai', 'o4-mini', 'medium', 'sys', [{'role': 'user', 'content': 'hi'}])
        assert p_med['reasoning'] == {'effort': 'medium', 'summary': 'auto'}
        p_none = ai_assist.build_responses_payload('openai', 'gpt-5', 'none', 'sys', [{'role': 'user', 'content': 'hi'}])
        assert p_none['reasoning'] == {'effort': 'none'}

        # 3. DeepSeek adapter: thinking + reasoning_effort mapping (medium->high) + strip reasoning_content from history
        captured = {}

        def fake_post_ds(url, headers=None, json=None, **kwargs):
            captured['url'] = url
            captured['headers'] = headers
            captured['payload'] = json
            return FakeResp(200, {
                'choices': [{
                    'message': {
                        'role': 'assistant',
                        'reasoning_content': '先分析工作日跨午夜规则，23:30 到 07:00 属于周一至周五。',
                        'content': '{"summary":"已生成工作日夜间关机策略","draft":{"mode":"scheduled","timezone":"Asia/Shanghai","windows":[{"days":[1,2,3,4,5],"start":"23:30","end":"07:00","label":"工作日夜间"}],"grace_before":5,"grace_after":10,"window_action":"skip","probe_interval":300,"clear_active_on_window":false,"suppress":{"offline":true,"heartbeat":true,"ddns":true,"links":true,"home_todo":true}}}',
                    }
                }],
                'usage': {'total_tokens': 320},
            })

        with patch.object(ai_assist.requests, 'post', side_effect=fake_post_ds):
            r_gen = c.post('/api/ai/generate', json=dict(
                scene='device_schedule',
                prompt='工作日晚上 11 点半到早上 7 点关机',
                context={'device_name': 'nas'},
                history=[
                    {'role': 'user', 'content': '帮我配开关机'},
                    {'role': 'assistant', 'content': '{"summary":"ok"}', 'reasoning_content': 'SHOULD_BE_STRIPPED'},
                ],
            ), headers=h)
            assert r_gen.status_code == 200
            dg = r_gen.json
            assert captured['url'] == 'https://api.deepseek.com/v1/chat/completions'
            assert captured['payload']['thinking'] == {'type': 'enabled'}
            assert captured['payload']['reasoning_effort'] == 'high'
            assert captured['payload']['response_format'] == {'type': 'json_object'}
            # Ensure no reasoning_content leaked into history messages
            assert all('reasoning_content' not in m for m in captured['payload']['messages'])
            assert dg['reasoning'].startswith('先分析工作日')
            assert dg['draft']['mode'] == 'scheduled'
            assert dg['draft']['windows'][0]['days'] == [1, 2, 3, 4, 5]

        # 4. Xiaomi MiMo Responses API adapter & reasoning extraction
        assert c.post('/api/ai/config', json=dict(
            provider='mimo',
            base_url='https://api.xiaomimimo.com/v1',
            model='mimo-v2.6-pro',
            protocol='responses',
            reasoning_effort='high',
            api_key='tp-mimo-key-123456',
        ), headers=h).status_code == 200

        def fake_post_mimo(url, headers=None, json=None, **kwargs):
            captured['url'] = url
            captured['payload'] = json
            return FakeResp(200, {
                'output': [
                    {'type': 'reasoning', 'summary': [{'type': 'summary_text', 'text': 'MiMo 思考过程：构造工作流步骤并补充触发器授权。'}]},
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': '{"summary":"每30分钟检查ecs根分区并通知","draft":{"name":"磁盘巡检","config":{"mode":"timer","minutes":30,"steps":[{"kind":"check","node":"ecs","action":"disk","field":1},{"kind":"notify","text":"已用 {x}"}],"grants":{}}}}'}]},
                ],
                'usage': {'total_tokens': 410},
            })

        with patch.object(ai_assist.requests, 'post', side_effect=fake_post_mimo):
            r_wf = c.post('/api/ai/generate', json=dict(scene='workflow', prompt='每30分钟查ecs磁盘并通知', context={'p': 1}), headers=h)
            assert r_wf.status_code == 200
            dwf = r_wf.json
            assert captured['url'] == 'https://api.xiaomimimo.com/v1/responses'
            assert captured['payload']['reasoning'] == {'effort': 'high'}
            assert 'MiMo 思考过程' in dwf['reasoning']
            assert dwf['draft']['config']['mode'] == 'timer'
            assert 'check:ecs:disk' in dwf['draft']['config']['grants']['trigger']

        # 5. Validate remaining 6 scenes (device_limits, api_route, mcp_instance, business_table, business_bucket, execution_job, deploy_env)
        ai_assist.data_fn = lambda: {'data': {'ecs': {'name': '本机'}}, 'links': {'uplink': {'name': '出口'}}, 'limits': {'busy': 90}}

        with server.app.app_context():
            lim_draft, _ = ai_assist.validate_scene_draft('device_limits', {'busy': 95, 'hot': 85, 'evil': 999, 'ram': 200}, {})
            assert lim_draft == {'busy': 95.0, 'hot': 85.0}

            route_draft, route_warn = ai_assist.validate_scene_draft('api_route', {
                'slug': 'home-health', 'source': 'devices', 'fields': ['online', 'cpu', 'bad_field'],
                'clients': [1, 999], 'rpm': 30, 'active': False,
                'options': {'aliases': {'online': 'cpu'}, 'anonymous': True, 'ids': ['ecs']},
            }, {'p': 1})
            assert route_draft['fields'] == ['online', 'cpu']
            assert route_draft['clients'] == [1]
            # Alias colliding with another unaliased field name ('cpu') must be dropped
            out_names = {route_draft['options']['aliases'].get(k, k) for k in route_draft['fields']}
            assert len(out_names) == len(route_draft['fields'])
            assert any('匿名' in w for w in route_warn)

            # Workflow event mode: sub must match hex string subscription id and pass flows.validate
            r_sub = c.post('/api/events', json=dict(op='create', p=1, repo='org/demo', topics='release'), headers=h)
            assert r_sub.status_code == 200
            sub_id = r_sub.json['id']
            wf_ev, _ = ai_assist.validate_scene_draft('workflow', {
                'name': '发布通知',
                'config': {
                    'mode': 'event', 'sub': sub_id, 'topic': 'release',
                    'steps': [{'kind': 'notify', 'text': 'released'}],
                },
            }, {'p': 1})
            assert wf_ev['config']['mode'] == 'event'
            assert wf_ev['config']['sub'] == sub_id

            mcp_draft, mcp_warn = ai_assist.validate_scene_draft('mcp_instance', {
                'slug': 'ops-ro', 'rpm': 120, 'enabled': True, 'methods': ['key', 'oauth', 'invalid'],
                'grants': {'1': ['devices', 'run', 'unknown_tool'], '999': ['devices']},
            }, {'p': 1})
            assert mcp_draft['methods'] == ['key', 'oauth']
            assert mcp_draft['grants'] == {'1': ['devices', 'run']}
            assert any('写入/执行' in w for w in mcp_warn)

            raw_cols = [
                {'name': 'id', 'type': 'number'},
                {'name': 'created', 'type': 'number'},
                {'name': '24h_avg', 'type': 'number'},
                {'name': 'room', 'type': 'text'},
                {'name': 'temp', 'type': 'number'},
                {'name': 'temp', 'type': 'text'},
            ] + [{'name': f'col_{i}', 'type': 'text'} for i in range(40)]
            tbl_draft, _ = ai_assist.validate_scene_draft('business_table', {
                'name': 'sensors_v2', 'cols': raw_cols,
            }, {'p': 1})
            col_names = [col['name'] for col in tbl_draft['cols']]
            assert 'id' not in col_names and 'created' not in col_names
            assert 'c_24h_avg' in col_names
            assert len(tbl_draft['cols']) == 32
            # Verify generated table draft is accepted by actual /api/business create endpoint
            r_tbl = c.post('/api/business', json=dict(
                op='create', p=1, name=tbl_draft['name'],
                fields={col['name']: col['type'] for col in tbl_draft['cols']},
            ), headers=h)
            assert r_tbl.status_code == 200

            bkt_draft, bkt_warn = ai_assist.validate_scene_draft('business_bucket', {
                'primary': 'nas', 'mode': 'fallback', 'replica': 'nas', 'fallback': 'nas',
                'quota': 4096, 'stage': 1024, 'cache': 9999, 'days': 30, 'enabled': True,
            }, {'p': 1})
            assert bkt_draft['replica'] == '' and bkt_draft['fallback'] == 'ecs'
            assert bkt_draft['quota'] == 2048 and bkt_draft['stage'] == 512 and bkt_draft['cache'] == 1440
            assert bkt_draft['days'] == 30
            assert any('30 天' in w for w in bkt_warn)
            assert any('备用存储' in w for w in bkt_warn)
            # Verify generated bucket draft is accepted by actual /api/business bucket endpoint
            r_bkt = c.post('/api/business', json=dict(op='bucket', p=1, c=1, **bkt_draft), headers=h)
            assert r_bkt.status_code == 200

            _, s3_warn = ai_assist.validate_scene_draft('business_bucket', {
                'primary': 's3', 'mode': 'stage', 'quota': 256, 'stage': 64, 'days': 0, 'enabled': True,
            }, {'p': 1})
            assert any('S3' in w for w in s3_warn)

            job_draft, job_warn = ai_assist.validate_scene_draft('execution_job', {
                'nodes': ['ecs', 'ghost'], 'action': 'load', 'samples': 5, 'gap': 10, 'timeout': 30, 'parallel': 2, 'retries': 1,
            }, {'p': 1})
            assert job_draft['nodes'] == ['ecs'] and job_draft['timeout'] > 40
            assert any('自动将单次超时调整' in w for w in job_warn)

            env_draft, _ = ai_assist.validate_scene_draft('deploy_env', {
                'entries': [
                    {'key': 'OBSERVE_ACCESS', 'value': 'domain', 'comment': '公网域名模式'},
                    {'key': 'OBSERVE_SSH_TARGETS', 'value': {'nas': 'monitor@192.168.1.10'}, 'comment': 'SSH 节点'},
                    {'key': 'EVIL_KEY', 'value': 'nope', 'comment': ''},
                ]
            }, {})
            assert len(env_draft['entries']) == 2
            assert 'OBSERVE_SSH_TARGETS={"nas":"monitor@192.168.1.10"}' in env_draft['text']

        # Clear key works
        r_clr = c.post('/api/ai/config', json=dict(op='clear_key', provider='mimo'), headers=h)
        assert r_clr.status_code == 200 and r_clr.json['profiles']['mimo']['has_key'] is False
