"""Shared settings. Process environment wins over the repository .env file."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

env = os.environ
file = Path(env.get("OBSERVE_ENV_FILE", Path(__file__).with_name(".env")))
if file.is_file():
    for line in file.read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.strip().partition("=")
        if re.fullmatch(r"OBSERVE_[A-Z0-9_]+", key.strip()):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            env.setdefault(key.strip(), value)

def origin(key):
    value = env.get(key, "").rstrip("/")
    if value:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.path or url.query or url.fragment or url.port == 0:
            raise ValueError(key)
    return value

def port(key, default):
    value = int(env.get("OBSERVE_"+key+"_PORT", default))
    if not 0 < value <= 65535:
        raise ValueError(key)
    return value

COLLECTOR = port("COLLECTOR", 13010)
ADMIN = port("COLLECTOR_ADMIN", 13011)
HEARTBEAT = port("HEARTBEAT", 14619)
LOCAL = f'http://127.0.0.1:{port("PLATFORM", 13020)}'
PUBLIC = origin("OBSERVE_PUBLIC_ORIGIN")
PRIVATE = origin("OBSERVE_PRIVATE_ORIGIN")
if PUBLIC and PUBLIC in (PRIVATE, LOCAL):
    raise ValueError("Public and private origins must be distinct")
ORIGINS = {PUBLIC, PRIVATE, LOCAL} - {""}
PRIVATE_IP = env.get("OBSERVE_PRIVATE_IP") or urlsplit(PRIVATE).hostname or ""
NAS = env.get("OBSERVE_NAS_SSH_TARGET", "")
SSH = json.loads(env.get("OBSERVE_SSH_TARGETS", "{}"))
LINKS = json.loads(env.get("OBSERVE_LINKS", "{}"))
for node, target in list(SSH.items()) + ([("nas", NAS)] if NAS else []):
    if node == "ecs" or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]{0,31}", node) or not re.fullmatch(r"[\w][\w.-]*@[\w.:_-]+", target):
        raise ValueError("Invalid SSH target")
