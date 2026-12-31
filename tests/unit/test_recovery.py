import hashlib
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'platform/backend'))
import repository
import vault


def test_live_wal_backup_and_credential_migration(tmp_path, monkeypatch):
    monkeypatch.setenv('CREDENTIALS_DIRECTORY', str(tmp_path))
    path = tmp_path / 'original.db'
    backup = tmp_path / 'copy.db'
    with closing(repository.connect(path)) as db:
        db.execute('pragma journal_mode=wal')
        db.execute('pragma wal_autocheckpoint=0')
        db.execute('create table signing(c integer primary key, key text)')
        db.execute("insert into signing values(1,'test-value')")
        vault.migrate(db, 'signing')
        encrypted = db.execute('select key from signing').fetchone()[0]
        assert encrypted.startswith('sealed:v1:') and 'test-value' not in encrypted
        assert Path(str(path) + '-wal').stat().st_size > 0
        repository.backup(db, backup)
    key = tmp_path / 'store-key'
    saved = key.read_bytes()
    with closing(repository.connect(backup)) as db:
        key.write_text('0' * 64)
        from nacl.exceptions import CryptoError
        with pytest.raises(CryptoError):
            vault.migrate(db, 'signing')
        assert not db.in_transaction
        key.write_bytes(saved)
        vault.migrate(db, 'signing')
        row = db.execute('select key from signing').fetchone()[0]
        assert row == encrypted and vault.reveal(row, 'signing:1') == 'test-value'
        with pytest.raises(ValueError):
            vault.reveal(row, 'signing:2')


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux NAS helper')
def test_damaged_object_can_be_removed(tmp_path):
    key = 'a' * 32 + '-' + hashlib.sha256(b'original').hexdigest()
    path = tmp_path / key
    path.write_bytes(b'corrupt')
    for operation, expected in [('get', 5), ('delete', 0), ('delete', 0)]:
        env = dict(os.environ, OBSERVE_NAS_STORE_ROOT=str(tmp_path),
                   SSH_ORIGINAL_COMMAND=operation + ' ' + key)
        result = subprocess.run([sys.executable, ROOT/'helpers/nas-store/nas_store.py'], env=env)
        assert result.returncode == expected
    assert not path.exists()


def test_mail_import_has_no_collector_side_effects(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT/'collector'), OBSERVE_DATA_DIR=str(tmp_path))
    subprocess.run([sys.executable, '-c', 'import mail_config'], cwd=tmp_path, env=env, check=True)
    assert not (tmp_path/'metrics.db').exists()
