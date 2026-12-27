"""Backup and restore of the settings. The Telegram sign-in and the web UI password are never part of it."""
import re
import time

from . import __version__, notify
from .arr import KINDS
from .config import app_list
from .logs import LEVELS, SIZES
from .service import MOST

KEEP = ("min_free_gb", "hours", "log_level", "log_size", "link", "presets", "connect")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
APP_ID = re.compile(r"[\w-]{1,40}")


class Broken(Exception):
    """The file isn't a backup we can use. The text says why."""


def make(cfg, state):
    return {"telegarr": __version__, "made": time.time(),
            "settings": {**{k: cfg[k] for k in KEEP if k in cfg}, "apps": app_list(cfg)},
            "names": state["names"], "history": state["history"], "keep": state["keep"], "totals": state["totals"]}


def need(ok, what):
    if not ok:
        raise Broken(f"This file isn't a Telegarr backup, or it is damaged ({what}).")


def text(value, what, most=2000):
    need(isinstance(value, str) and len(value) <= most, what)
    return value


def whole(value, what, low=0):
    need(isinstance(value, (int, float)) and not isinstance(value, bool) and value >= low, what)
    return value


def items(value, what, kind=list, most=5000):
    need(isinstance(value, kind) and len(value) <= most, what)
    return value


def read_app(a):
    need(isinstance(a, dict) and a.get("kind") in KINDS, "apps")
    out = {k: text(a.get(k) or "", f"apps, {k}") for k in ("id", "name", "url", "key", "local_dir", "app_dir")}
    need(APP_ID.fullmatch(out["id"]) and out["name"] and re.fullmatch(r"https?://[^/\s]+\S*", out["url"])
         and out["local_dir"].startswith("/"), "apps")
    return {**out, "kind": a["kind"]}


def read_preset(p, apps):
    need(isinstance(p, dict), "presets")
    out = {k: text(p.get(k), f"presets, {k}") for k in ("id", "name", "app", "folder", "monitor", "type")}
    need(out["app"] in apps, "presets")
    return {**out, "profile": int(whole(p.get("profile"), "presets")),
            "tags": [text(t, "presets", 100) for t in items(p.get("tags"), "presets")]}


def read_connect(c):
    need(isinstance(c, dict), "alerts")
    out = {}
    for k in notify.SERVICES:
        s = c.get(k)
        if not s:
            continue
        need(isinstance(s, dict), "alerts")
        url = text(s.get("url") or "", "alerts")
        need(not url or notify.valid_url(k, url), "alerts")
        out[k] = {"on": s.get("on") is True and bool(url), "url": url,
                  "triggers": [t for t in items(s.get("triggers"), "alerts") if t in notify.TRIGGERS]}
        if k == "discord":
            look = {f: text(s.get(f, d), "alerts") for f, d in (("username", "Telegarr"), ("avatar", ""))}
            need(not notify.look_problem(**look), "alerts")
            out[k].update(look)
    return out


def read_import(x):
    need(isinstance(x, dict) and x.get("kind") in KINDS, "history")
    out = {k: text(x.get(k), "history") for k in ("title", "app", "how", "file")}
    out.update(kind=x["kind"], at=whole(x.get("at"), "history"))
    if isinstance(x.get("app_id"), str) and isinstance(x.get("title_id"), int):
        out.update(app_id=x["app_id"][:40], title_id=x["title_id"])
    if isinstance(x.get("size"), int):
        out["size"] = x["size"]
    if x.get("result") in ("cancelled", "dismissed"):
        out["result"] = x["result"]
    if isinstance(x.get("msg"), int) and isinstance(x.get("channel"), int):
        out.update(msg=x["msg"], channel=x["channel"])
    return out


def read(data):
    """Check every part of a backup and leave out what doesn't belong. Raises Broken."""
    need(isinstance(data, dict) and isinstance(data.get("telegarr"), str) and isinstance(data.get("settings"), dict), "start")
    s, new = data["settings"], {}
    apps = [read_app(a) for a in items(s.get("apps"), "apps", most=50)]
    ids = {a["id"] for a in apps}
    need(len(ids) == len({a["name"].lower() for a in apps}) == len(apps), "apps")
    if "min_free_gb" in s:
        new["min_free_gb"] = int(whole(s["min_free_gb"], "free space"))
    if s.get("hours"):
        h = s["hours"]
        need(isinstance(h, dict) and all(TIME.fullmatch(str(h.get(k))) for k in ("from", "to")), "hours")
        new["hours"] = {"on": h.get("on") is True and h["from"] != h["to"], "from": h["from"], "to": h["to"]}
    if s.get("log_level") in LEVELS:
        new["log_level"] = s["log_level"]
    if type(s.get("log_size")) is int and s["log_size"] in SIZES:
        new["log_size"] = s["log_size"]
    if s.get("link"):
        need(re.fullmatch(r"https?://[^/\s?#@]+", text(s["link"], "link")), "link")
        new["link"] = s["link"]
    new["presets"] = [read_preset(p, ids) for p in items(s.get("presets") or [], "presets")]
    new["connect"] = read_connect(s.get("connect") or {})
    names = {}
    for k, n in items(data.get("names") or {}, "names", dict).items():
        need(isinstance(n, dict) and isinstance(n.get("show"), int), "names")
        names[text(k, "names", 300)] = {"show": n["show"], "at": whole(n.get("at", 0), "names"),
                                        **{f: text(n.get(f), "names") for f in ("name", "app", "title")}}
    history = [read_import(x) for x in items(data.get("history") or [], "history")]
    t = items(data.get("totals") or {}, "totals", dict)
    totals = {k: int(whole(t.get(k, 0), "totals")) for k in ("radarr", "sonarr", "bytes")}
    totals["since"] = whole(t["since"], "totals") if t.get("since") else None
    keep = data.get("keep")                          # not in backups from before 0.15.0
    need(keep is None or type(keep) is int and 1 <= keep <= MOST, "history")
    return {"settings": new, "apps": apps, "names": names, "history": history, "keep": keep, "totals": totals}


def merge(state, new):
    """Put remembered names and history back, next to whatever happened since the backup."""
    state["names"].update(new["names"])
    seen = {(x["title"], x["at"]) for x in state["history"]}
    state["history"] = sorted(state["history"] + [x for x in new["history"] if (x["title"], x["at"]) not in seen],
                              key=lambda x: -x["at"])
    state["keep"] = new.get("keep") or state["keep"]
    mine, theirs = state["totals"], new["totals"]
    more = theirs["radarr"] + theirs["sonarr"] > mine["radarr"] + mine["sonarr"]
    state["totals"] = dict(theirs if more else mine)
