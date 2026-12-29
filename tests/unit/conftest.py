import os
import pytest


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    for key in list(os.environ):
        if key.startswith('OBSERVE_'):
            monkeypatch.delenv(key)
    monkeypatch.setenv('OBSERVE_ENV_FILE', os.devnull)
    monkeypatch.setenv('OBSERVE_PUBLIC_ORIGIN', 'https://public.example.org')
