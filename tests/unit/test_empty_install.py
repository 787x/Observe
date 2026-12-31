import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def test_empty_install(tmp_path):
    env = dict(os.environ, OBSERVE_PUBLIC_ORIGIN='', OBSERVE_DATA_DIR=str(tmp_path / 'collector'),
               OBSERVE_PLATFORM_DATA_DIR=str(tmp_path / 'platform'))
    env['PYTHONPATH'] = os.pathsep.join(str(ROOT / p) for p in ('collector', 'platform/backend'))
    subprocess.run([sys.executable, '-c', """
import json, observe
data = json.loads(observe.api())
assert list(data['devices']) == ['ecs']
assert not data['links'] and not observe.ddns.records and not data['mail']
import server, execution, services, observe_config
assert not observe_config.NAS and not execution.SSH and not observe_config.PUBLIC
assert server.app.url_map.bind('localhost').match('/')[0]=='homepage'
assert server.app.url_map.bind('localhost').match('/api/home')[0]=='home_api'
with server.app.app_context():
    assert server.sql('select count(*) from managed_services').fetchone()[0] == 0
    assert execution.q('select count(*) from nodes').fetchone()[0] == 1
"""], cwd=tmp_path, env=env, check=True)


def test_env_precedence_and_origins(tmp_path):
    path = tmp_path / '.env'
    path.write_text('OBSERVE_PUBLIC_ORIGIN=https://ignored.example.org\n'
                    'OBSERVE_PRIVATE_ORIGIN="http://private.example.org:3020/"\n'
                    'OBSERVE_PLATFORM_PORT=14020\n')
    subprocess.run([sys.executable, '-c', """
import observe_config as config
assert config.ORIGINS == {'https://public.example.org', 'http://private.example.org:3020', 'http://127.0.0.1:14020'}
"""], env=dict(os.environ, OBSERVE_ENV_FILE=str(path)), cwd=ROOT, check=True)
