"""Versioned, authenticated storage. The deployment owns the external master key."""
import os
from pathlib import Path
from nacl.secret import SecretBox
from nacl.utils import random
from nacl.encoding import Base64Encoder

PREFIX = 'sealed:v1:'


def _box(create=False):
    path = Path(os.environ['CREDENTIALS_DIRECTORY']) / 'store-key'
    if create and not path.exists() and os.getenv('OBSERVE_WORKERS') != '1':
        # Standalone development only. Production credentials are read-only.
        with open(path, 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            stream.write(random(SecretBox.KEY_SIZE).hex())
    return SecretBox(bytes.fromhex(path.read_text().strip()))


def seal(value, context):
    payload = (context + '\0' + value).encode()
    return PREFIX + _box(create=True).encrypt(payload, encoder=Base64Encoder).decode()


def reveal(value, context):
    if not value.startswith(PREFIX):
        return value
    payload = _box().decrypt(value[len(PREFIX):].encode(), encoder=Base64Encoder).decode()
    label, _, plain = payload.partition('\0')
    if label != context:
        raise ValueError('Credential context mismatch')
    return plain


def migrate(connection, table):
    select, update = {
        'signing': ('select c,key from signing', 'update signing set key=? where c=?'),
        'cloud': ('select id,config from cloud', 'update cloud set config=? where id=?'),
    }[table]
    connection.execute('pragma secure_delete=on')
    with connection:
        connection.execute('begin immediate')
        for ident, value in connection.execute(select).fetchall():
            context = f'{table}:{ident}'
            if value.startswith(PREFIX):
                reveal(value, context)
            else:
                encrypted = seal(value, context)
                if reveal(encrypted, context) != value:
                    raise ValueError('Credential migration failed')
                connection.execute(update, (encrypted, ident))
