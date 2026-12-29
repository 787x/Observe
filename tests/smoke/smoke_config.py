import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import observe_config as config


def required(key):
    value = config.env.get('OBSERVE_' + key)
    if not value:
        raise RuntimeError('Set OBSERVE_' + key + ' for this smoke test')
    return value


def public():
    return required('PUBLIC_ORIGIN').rstrip('/')


def private():
    return config.PRIVATE or config.LOCAL


def ssh():
    return required('SMOKE_SSH')


def password():
    return required('SMOKE_PASSWORD')


def nas():
    return required('NAS_SSH_TARGET')


def render(script):
    """Substitute validated paths into remote test scripts."""
    import re
    for original, key in (
        ('/var/lib/observe-v2', 'OBSERVE_PLATFORM_DATA_DIR'),
        ('/etc/observe-nas-key', 'OBSERVE_SMOKE_NAS_KEY'),
        ('/etc/observe-nas-hosts', 'OBSERVE_SMOKE_NAS_HOSTS'),
    ):
        value = config.env.get(key) or original
        if not re.fullmatch(r'/[a-zA-Z0-9_./-]+', value):
            raise ValueError(key)
        script = script.replace(original, value.rstrip('/'))
    return script.replace('__NAS__', nas()) if '__NAS__' in script else script
