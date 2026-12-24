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


# ---------------------------------------------------------------- the Radarrs and Sonarrs

FIELDS = ("url", "key", "local_dir", "app_dir")


def app_list(cfg):
    """[{id, name, kind, url, key, local_dir, app_dir}]. Up to 0.5.0 there was one of each, in flat settings."""
    if "apps" in cfg:
        return cfg["apps"]
    return [{"id": k, "name": k.capitalize(), "kind": k, **{f: cfg.get(f"{k}_{f}") or "" for f in FIELDS}}
            for k in ("radarr", "sonarr") if cfg.get(f"{k}_url")]


def set_apps(cfg, apps):
    """Also keeps the old flat settings up to date, so going back to an older version still works."""
    cfg["apps"] = apps
    for k in ("radarr", "sonarr"):
        first = next((a for a in apps if a["kind"] == k), None)
        for f in FIELDS:
            if first:
                cfg[f"{k}_{f}"] = first[f]
            else:
                cfg.pop(f"{k}_{f}", None)


def now_open(hours, at):
    """May downloads start at this time of day ("HH:MM")? The end can be after midnight."""
    if not (hours or {}).get("on"):
        return True
    start, end = hours["from"], hours["to"]
    return start <= at < end if start < end else at >= start or at < end
