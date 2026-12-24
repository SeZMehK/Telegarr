"""Paths, settings and the files Telegarr keeps in its data folder."""
import json
import os
from pathlib import Path

DATA = Path(os.environ.get("TELEGARR_DATA", "/var/lib/telegarr"))
CONFIG = DATA / "config.json"
SESSION = DATA / "telegram"        # telegram.session is a full Telegram login
STATE = DATA / "state.json"

MARKER = ".telegarr-storage"       # proves the real storage is mounted
INCOMING = ".incoming"             # unfinished downloads


def write_private(path, data):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def load_config():
    return json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
