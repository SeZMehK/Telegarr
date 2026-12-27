"""The web UI: a small JSON API and the files in static/. Off until a password is set."""
import asyncio
import logging
import re
import secrets
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from aiohttp import web
from telethon import utils

from . import __version__, backup, notify
from .arr import KINDS, Arr, Ask, Attention, app_sees_folder, check_app, ep_label, is_library
from .auth import SESSION_DAYS, Sessions, check_password, same_username
from .config import CONFIG, app_list, set_apps, write_private
from .importing import NotReady, add_title, choices, episodes_after_adding, lookup
from .matching import parse, pick_episodes, search
from .logs import LEVELS, SIZES
from .posters import Posters, image_type
from .service import HISTORY, MOST, Refused, State, make_apps
from .signin import SignIn, SignInError, choose, open_socket, save_channel
from .storage import prepare_folder, storage_ready
from .telegram import own_channels

STATIC = Path(__file__).parent / "static"
PORT = 8990
COOKIE = "telegarr"
REPO_FILE = Path("/etc/telegarr/repo")
OPEN = {"/api/login"}                      # everything else under /api needs a sign-in

log = logging.getLogger("telegarr")


def bad(text, status=400, **more):
    return web.json_response({"error": text, **more}, status=status)


@web.middleware
async def guard(request, handler):
    ui = request.app[UI_KEY]
    if request.path.startswith("/api/"):
        # A page on another site can't add this header, so it can't act through your sign-in
        if request.method != "GET" and request.headers.get("X-Telegarr") != "1":
            return bad("Missing header.", 403)
        if request.path not in OPEN and not ui.sessions.valid(request.cookies.get(COOKIE)):
            return bad("Sign in first.", 401)
    try:
        response = await handler(request)
    except web.HTTPException as e:
        response = e if e.status < 400 else bad(e.reason, e.status)
    except Ask as e:                         # only when a file would be replaced
        response = bad(str(e), 409, **e.data)
    except (Refused, SignInError, Attention) as e:
        response = bad(str(e))
    except (KeyError, TypeError, ValueError) as e:
        log.warning("Bad request to %s: %r", request.path, e)
        response = bad("That request didn't make sense.")
    except OSError as e:
        response = bad(f"That didn't work: {e}", 502)
    response.headers.update({
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                                   "img-src 'self'; connect-src 'self'; manifest-src 'self'; form-action 'self'; "
                                   "base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Cache-Control": response.headers.get("Cache-Control") or (
            "no-store" if request.path.startswith("/api/") else "no-cache")})
    return response


async def body(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


class UI:
    def __init__(self, drop, cfg, logs, restart=None, problem=""):
        self.running, self.cfg, self.logs = drop, cfg, logs      # drop is None until Telegram is set up
        self.restart, self.problem = restart or asyncio.Event(), problem
        self.signin, self.account = SignIn(cfg), None
        self.posters = drop.posters if drop else Posters()
        self.sessions = Sessions()
        self.login_lock = asyncio.Lock()   # one password check at a time: they are slow on purpose
        self.there, self.checked, self.checking = {}, 0, None      # app id -> does it answer?

    @property
    def drop(self):
        if not self.running:
            raise Refused("Sign in to Telegram first, under Settings > Telegram.")
        return self.running

    @property
    def apps(self):
        return self.running.apps if self.running else make_apps(self.cfg)

    def routes(self):
        return [web.post("/api/login", self.login), web.post("/api/logout", self.logout),
                web.get("/api/state", self.state), web.get("/api/system", self.system),
                web.get("/api/latest", self.latest),
                web.get("/api/settings", self.settings), web.post("/api/settings", self.save_settings),
                web.post("/api/apps", self.save_app), web.post("/api/apps/test", self.test_app),
                web.post("/api/apps/delete", self.delete_app),
                web.get("/api/connect", self.connect), web.post("/api/connect", self.save_connect),
                web.post("/api/connect/test", self.test_connect),
                web.get("/api/telegram", self.telegram), web.post("/api/telegram/start", self.telegram_start),
                web.post("/api/telegram/cancel", self.telegram_cancel),
                web.post("/api/telegram/finish", self.telegram_finish),
                web.get("/api/telegram/channels", self.telegram_channels),
                web.post("/api/telegram/channel", self.telegram_channel),
                web.post("/api/cancel", self.cancel), web.post("/api/retry", self.retry),
                web.post("/api/again", self.again), web.post("/api/keep", self.keep),
                web.post("/api/dismiss", self.dismiss), web.post("/api/pick", self.pick),
                web.get("/api/library", self.library), web.get("/api/episodes", self.episodes),
                web.get("/api/lookup", self.lookup), web.get("/api/poster", self.poster), web.get("/api/choices", self.choices), web.get("/api/recycles", self.recycles),
                web.post("/api/presets", self.save_preset), web.post("/api/presets/delete", self.delete_preset),
                web.post("/api/backup", self.backup), web.post("/api/restore", self.restore),
                web.post("/api/add", self.add), web.post("/api/show", self.show), web.post("/api/watch", self.watch),
                web.post("/api/pause", self.pause), web.post("/api/top", self.top),
                web.get("/api/events", self.events), web.post("/api/events/clear", self.clear_events),
                web.get("/api/logs", self.log_files), web.get("/api/logs/{name}", self.log_file),
                web.post("/api/logs/delete", self.delete_logs),
                web.get("/api/general", self.general), web.post("/api/general", self.save_general),
                web.get("/api/names", self.names), web.post("/api/names/forget", self.forget_name),
                web.get("/", self.page), web.static("/static", STATIC)]

    async def page(self, request):
        return web.FileResponse(STATIC / "index.html")

    # ---------------- sign-in

    async def wrong_password(self, request, password, username=None):
        """The answer to send when the password or username is wrong, or None when they are right."""
        address = request.remote or "?"
        async with self.login_lock:
            if self.sessions.blocked(address):
                return bad("Too many wrong tries. Wait 15 minutes and try again.", 429)
            right = await asyncio.to_thread(check_password, str(password)[:1000], self.cfg["web_password"])
            if username is not None:                 # checked last, so the time it takes doesn't tell which was wrong
                right = same_username(str(username)[:200], self.cfg) and right
            if not right:
                self.sessions.failed(address)
                what = "password" if username is None else "username or password"
                log.warning("Web UI: wrong %s from %s", what, address)
                return bad(f"Wrong {what}.", 403)
        return None

    async def login(self, request):
        b = await body(request)
        wrong = await self.wrong_password(request, b["password"], b["username"])
        if wrong:
            return wrong
        response = web.json_response({"ok": True})
        response.set_cookie(COOKIE, self.sessions.create(), max_age=SESSION_DAYS * 86400, httponly=True,
                            samesite="Strict", secure=request.secure, path="/")
        return response

    async def logout(self, request):
        self.sessions.end(request.cookies.get(COOKIE))
        response = web.json_response({"ok": True})
        response.del_cookie(COOKIE, path="/")
        return response

    # ---------------- activity

    async def reach(self):
        async def ask(app):
            try:
                await asyncio.to_thread(check_app, app)
                return app.id, True
            except ValueError:
                return app.id, False
        self.there = dict(await asyncio.gather(*map(ask, self.apps)))
        self.checked = time.monotonic()

    def look(self):
        """See which apps answer: once a minute, sooner while one is down, and only while the page is open."""
        pause = 60 if all(self.there.get(a.id) for a in self.apps) else 15
        if (not self.checking or self.checking.done()) and (not self.checked or time.monotonic() - self.checked > pause):
            self.checking = asyncio.ensure_future(self.reach())

    async def state(self, request):
        self.look()
        view = self.running.view() if self.running else {
            "active": None, "queue": [], "attention": [], "history": [], "keep": HISTORY, "totals": {"radarr": 0, "sonarr": 0, "bytes": 0, "since": None}, "held": None, "hours": None}
        h = view["history"]                  # long, and it seldom changes: only sent when the page doesn't have it yet
        view["history_id"] = f"{len(h)}/{h[0]['at']}/{h[-1]['at']}" if h else "0"
        if request.query.get("have") == view["history_id"]:
            del view["history"]
        answer = web.json_response({**view, "most": MOST, "apps": [{"id": a.id, "name": a.name, "kind": a.kind, "ok": self.there.get(a.id)}
                                                   for a in self.apps],
                                  "channel": self.cfg.get("channel") or "", "version": __version__,
                                  "problem": self.problem,
                                  "connected": bool(self.running) and self.running.client.is_connected()})
        answer.enable_compression()          # the page asks every 2 seconds
        return answer

    async def cancel(self, request):
        await self.drop.cancel(int((await body(request))["id"]))
        return web.json_response({"ok": True})

    async def retry(self, request):
        for mid in self.mids(await body(request)):
            await self.drop.retry(mid)
        return web.json_response({"ok": True})

    async def again(self, request):
        b = await body(request)
        await self.drop.redownload(b.get("at"), b.get("title"))
        return web.json_response({"ok": True})

    async def keep(self, request):
        return web.json_response({"removed": self.drop.keep((await body(request))["count"])})

    async def dismiss(self, request):
        b, gone = await body(request), 0
        for mid in self.mids(b):
            gone += await self.drop.dismiss(mid, b.get("delete") is True)
        return web.json_response({"deleted": gone})

    @staticmethod
    def mids(b):
        """The waiting videos meant: one, or all episodes of a show."""
        ids = b["ids"] if "ids" in b else [b["id"]]
        if not isinstance(ids, list) or not ids:
            raise ValueError("ids")
        return sorted({int(i) for i in ids})         # oldest first, so a season stays in order

    async def show(self, request):
        """All these episodes belong to one show in the library."""
        b = await body(request)
        mids = self.mids(b)
        title = await self.drop.use_show(mids, b["app"], int(b["show"]))
        return web.json_response({"label": title, "count": len(mids)})

    async def watch(self, request):
        b = await body(request)
        if b.get("on") is not True:
            self.drop.unwatch(self.mids(b))
            return web.json_response({"ok": True})
        found = await self.drop.watch(self.mids(b), b["app"], b["q"])
        return web.json_response({"found": bool(found)})

    async def pause(self, request):
        self.drop.pause((await body(request))["on"] is True)
        return web.json_response({"ok": True})

    async def top(self, request):
        b = await body(request)
        self.drop.move_up(int(b["id"]), b.get("now") is True)
        return web.json_response({"ok": True})

    async def names(self, request):
        apps = {a.id: a.name for a in self.apps}
        known = self.running.state.d["names"] if self.running else {}
        return web.json_response([{"key": k, "name": n["name"], "title": n["title"], "app": apps[n["app"]]}
                                  for k, n in sorted(known.items()) if n["app"] in apps])

    async def forget_name(self, request):
        self.drop.forget_name(str((await body(request))["key"]))
        return web.json_response({"ok": True})

    async def pick(self, request):
        b = await body(request)
        ids = {"movie": int(b["movie"])} if "movie" in b else {
            "show": int(b["show"]), "episodes": [int(e) for e in b["episodes"]]}
        app = self.app(b["app"])
        if (app.kind == "radarr") != ("movie" in ids):
            raise ValueError("app")
        label, queued = await self.drop.pick(int(b["id"]), app.id, ids, replace=b.get("replace") is True)
        return web.json_response({"label": label, "queued": queued})

    # ---------------- library

    def app(self, app_id):
        app = next((a for a in self.apps if a.id == app_id), None)
        if not app:
            raise Refused("That Radarr or Sonarr isn't set up any more.")
        return app

    async def library(self, request):
        app = self.app(request.query["app"])
        found = await asyncio.to_thread(lambda: search(app.library(), request.query.get("q", "")[:200]))
        return web.json_response([{"id": x["id"], "title": x["title"], "year": x.get("year"),
                                   "has_file": bool(x.get("hasFile"))} for x in found])

    async def episodes(self, request):
        app = self.app(request.query["app"])
        eps = await asyncio.to_thread(app.call, "GET", f"episode?seriesId={int(request.query['show'])}")
        eps.sort(key=lambda e: (e["seasonNumber"], e["episodeNumber"]), reverse=True)
        return web.json_response([{"id": e["id"], "label": ep_label([e]), "title": e.get("title") or "",
                                   "aired": e.get("airDate") or "", "has_file": bool(e.get("hasFile"))} for e in eps])

    async def lookup(self, request):
        """Titles that aren't in the library yet."""
        text = request.query.get("q", "").strip()[:200]
        app = self.app(request.query["app"])
        found = await asyncio.to_thread(lookup, app, text) if text else []
        return web.json_response(self.posters.remember(app.id, found))

    async def poster(self, request):
        """The poster of a title in the library (id), or of one that a search found (new)."""
        q, app = request.query, self.app(request.query["app"])
        title, url = None, None
        if "id" in q:
            title = int(q["id"])
        else:
            new = int(q["new"])
            waiting = self.running.state.d["attention"].values() if self.running else []
            url = self.posters.found.get((app.id, new)) or next(
                (a["found"].get("poster") for a in waiting if a.get("found")
                 and (a["found"]["app"], a["found"]["key"]) == (app.id, new)), None)
        data = None
        if title or url:
            data = await asyncio.get_running_loop().run_in_executor(self.posters.pool, self.posters.get, app, title, url)
        if not data:
            raise web.HTTPNotFound(reason="No poster.")
        return web.Response(body=data, content_type=image_type(data), headers={"Cache-Control": "private, max-age=86400"})

    async def choices(self, request):
        app = self.app(request.query["app"])
        return web.json_response({**await asyncio.to_thread(choices, app),
                                  "presets": [p for p in self.cfg.get("presets") or [] if p["app"] == app.id]})

    async def recycles(self, request):
        return web.json_response(await asyncio.to_thread(self.app(request.query["app"]).recycles))

    async def save_preset(self, request):
        """Folder, profile and tags under one name. Saving the same name again replaces it."""
        b = await body(request)
        app, name, tags = self.app(b["app"]), " ".join(str(b["name"]).split())[:40], b.get("tags") or []
        if not name:
            raise Refused("Give the preset a name.")
        if not isinstance(tags, list) or not all(isinstance(t, str) and 0 < len(t) <= 50 for t in tags):
            raise ValueError("tags")
        have = await asyncio.to_thread(choices, app)
        new = {"id": secrets.token_hex(4), "name": name, "app": app.id, "folder": str(b["folder"]), "profile": int(b["profile"]),
               "monitor": str(b.get("monitor") or "none"), "type": str(b.get("series_type") or "standard"), "tags": tags}
        if new["folder"] not in [f["path"] for f in have["folders"]] or new["profile"] not in [p["id"] for p in have["profiles"]]:
            raise Refused(f"Pick one of {app.name}'s folders and quality profiles.")
        others = [p for p in self.cfg.get("presets") or [] if (p["app"], p["name"].lower()) != (app.id, name.lower())]
        if len(others) >= 50:
            raise Refused("That's a lot of presets. Remove one first, under Settings > Titles.")
        self.store({**self.cfg, "presets": [*others, new]})
        return web.json_response(new)

    async def delete_preset(self, request):
        gone = (await body(request))["id"]
        self.store({**self.cfg, "presets": [p for p in self.cfg.get("presets") or [] if p["id"] != gone]})
        return web.json_response({"ok": True})

    async def add(self, request):
        """Add a missing title, then take the waiting video as that title."""
        b = await body(request)
        mids, app, tags = self.mids(b), self.app(b["app"]), b.get("tags") or []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ValueError("tags")
        mid, stem = mids[0], [self.drop.entry(m)["stem"] for m in mids][0]
        try:
            new = await asyncio.to_thread(add_title, app, int(b["key"]), str(b["folder"]), int(b["profile"]),
                                          str(b.get("monitor") or "none"), str(b.get("series_type") or "standard"), tags)
        except NotReady:
            self.drop.not_found(mids)
            raise
        log.info("Added to %s: %s", app.name, str(b.get("title") or "")[:200])
        if app.kind == "radarr":
            ids = {"movie": new}
        else:
            eps = await asyncio.to_thread(episodes_after_adding, app, new)
            if len(mids) > 1:
                return web.json_response({"label": await self.drop.use_show(mids, app.id, new), "count": len(mids)})
            mine = pick_episodes(eps, (await asyncio.to_thread(parse, app, stem)).get("parsedEpisodeInfo"))
            if not mine:                             # it's in the library now, but which episode is this?
                return web.json_response({"show": new, "ready": bool(eps)})
            ids = {"show": new, "episodes": [e["id"] for e in mine]}
        label, queued = await self.drop.pick(mid, app.id, ids)
        return web.json_response({"label": label, "queued": queued})

    # ---------------- settings

    async def settings(self, request):
        return web.json_response({"min_free_gb": self.cfg.get("min_free_gb", 20), "clock": time.strftime("%H:%M"),
                                  "hours": self.cfg.get("hours") or {"on": False, "from": "23:00", "to": "07:00"}, "apps": [
            {**{k: a[k] for k in ("id", "name", "kind", "url", "local_dir", "app_dir")},
             "has_key": bool(a["key"])} for a in app_list(self.cfg)],
            "presets": self.cfg.get("presets") or []})      # the key itself never leaves

    def store(self, new):
        write_private(CONFIG, new)
        self.cfg.clear()
        self.cfg.update(new)
        if self.running:
            self.running.apps = make_apps(new)
            self.running.hours = new.get("hours") or {}
            self.running.wake.set()
            self.running.min_free = new.get("min_free_gb", 20) * 1024**3
        self.checked = 0                 # see whether the apps answer with the new settings
        log.info("Settings saved in the web UI")

    async def try_app(self, s):
        """Check the settings for one app. Returns (its settings, message) or raises Refused."""
        apps = app_list(self.cfg)
        old = next((a for a in apps if a["id"] == s["id"]), None) if s.get("id") else None
        if s.get("id") and not old:
            raise Refused("That Radarr or Sonarr isn't set up any more.")
        kind = old["kind"] if old else s["kind"]
        if kind not in KINDS:
            raise ValueError("kind")
        name = " ".join(str(s.get("name") or "").split())[:40] or KINDS[kind]
        if any(a["name"].lower() == name.lower() for a in apps if a is not old):
            raise Refused(f"You already have one called {name}. Give this one another name.")
        url = str(s.get("url") or "").strip().rstrip("/")
        if "://" not in url:
            url = "http://" + url
        if not re.match(r"https?://[^/\s]+", url):
            raise Refused(f"{name}: enter its address, like http://192.0.2.10:7878.")
        key = str(s.get("key") or "").strip()
        if not key:
            # Never send the saved key to a new address
            if not old or url != old["url"] or not old["key"]:
                raise Refused(f"{name}: enter the API key too, because the address is new.")
            key = old["key"]
        local = str(s.get("local_dir") or "").strip().rstrip("/")
        app = Arr(name, url, key, local, str(s.get("app_dir") or "").strip().rstrip("/"), kind)
        try:
            version = await asyncio.to_thread(check_app, app)
        except ValueError as e:
            raise Refused(str(e)) from e
        if await asyncio.to_thread(is_library, app):
            raise Refused(f"{app.app_dir} is one of {name}'s library folders. Give Telegarr a folder of its own.")
        problem = await asyncio.to_thread(prepare_folder, local)
        if problem:
            raise Refused(f"{name} download folder: {problem}")
        sees = await asyncio.to_thread(app_sees_folder, app)
        if sees is False:
            raise Refused(f"{name} {version} is connected, but it doesn't see {app.app_dir}.")
        new = {"id": old["id"] if old else f"{kind}-{secrets.token_hex(4)}", "name": name, "kind": kind, "url": app.url,
               "key": key, "local_dir": app.local_dir, "app_dir": app.app_dir}
        return new, f"{name} {version} is connected" + (" and sees the folder." if sees else ".")

    async def test_app(self, request):
        _, message = await self.try_app(await body(request))
        return web.json_response({"message": message})

    async def save_app(self, request):
        new, message = await self.try_app(await body(request))
        cfg, apps = dict(self.cfg), app_list(self.cfg)
        known = any(a["id"] == new["id"] for a in apps)
        set_apps(cfg, [new if a["id"] == new["id"] else a for a in apps] if known else [*apps, new])
        self.store(cfg)
        return web.json_response({"message": f"Saved. {message}"})

    async def delete_app(self, request):
        app_id = (await body(request))["id"]
        apps = app_list(self.cfg)
        left = [a for a in apps if a["id"] != app_id]
        if len(left) == len(apps):
            raise Refused("That one is already removed.")
        d = self.running
        if d and (d.busy or any((j.choice or {}).get("app", app_id) == app_id for j in [d.active, *d.pending] if j)):
            raise Refused("Videos are still on their way to it. Wait for them, or cancel them first.")
        cfg = dict(self.cfg)
        set_apps(cfg, left)
        cfg["presets"] = [p for p in cfg.get("presets") or [] if p["app"] != app_id]
        self.store(cfg)
        return web.json_response({"ok": True})

    async def save_settings(self, request):
        b = await body(request)
        free, hours = int(b["min_free_gb"]), b.get("hours") or self.cfg.get("hours") or {}
        if not 0 <= free <= 100000:
            raise Refused("Free space to keep must be 0 or more.")
        if hours:
            hours = {"on": hours.get("on") is True, "from": str(hours["from"]), "to": str(hours["to"])}
            if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hours[k]) for k in ("from", "to")):
                raise Refused("Enter both times, like 23:00.")
            if hours["on"] and hours["from"] == hours["to"]:
                raise Refused("The two times are the same. Turn the download hours off to allow the whole day.")
        self.store({**self.cfg, "min_free_gb": free, "hours": hours})
        return web.json_response({"ok": True})

    # ---------------- Telegram

    async def telegram(self, request):
        if self.running and self.account is None:
            me = await self.running.client.get_me()
            self.account = getattr(me, "first_name", None) or "your account"
        return web.json_response({
            "signed_in": bool(self.running), "account": self.account or "", "problem": self.problem,
            "channel": self.cfg.get("channel") or "", "api_id": str(self.cfg.get("api_id") or ""),
            "has_hash": bool(self.cfg.get("api_hash")), **self.signin.view()})

    async def telegram_start(self, request):
        b = await body(request)
        api_id = str(b.get("api_id") or "").strip() or str(self.cfg.get("api_id") or "")
        api_hash = str(b.get("api_hash") or "").strip()
        if not api_hash:
            if api_id != str(self.cfg.get("api_id") or "") or not self.cfg.get("api_hash"):
                raise Refused("Enter the api_hash that belongs to this api_id.")
            api_hash = self.cfg["api_hash"]
        if not re.fullmatch(r"\d{1,12}", api_id) or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
            raise Refused("The api_id is a number, and the api_hash has 32 letters and digits. "
                          "Both are at my.telegram.org.")
        await self.signin.start(api_id, api_hash)
        return web.json_response(self.signin.view())

    async def telegram_cancel(self, request):
        await self.signin.cancel()
        return web.json_response({"ok": True})

    async def telegram_finish(self, request):
        b = await body(request)
        self.not_while_importing()
        await self.signin.finish(b.get("id"), b.get("create"))
        self.restart_soon()
        return web.json_response({"ok": True})

    async def telegram_channels(self, request):
        return web.json_response([{"id": utils.get_peer_id(c), "title": c.title}
                                  for c in await own_channels(self.drop.client)])

    async def telegram_channel(self, request):
        """Watch another channel of the same account."""
        b, client = await body(request), self.drop.client
        self.not_while_importing()
        channel = await choose(client, await own_channels(client), b.get("id"), b.get("create"))
        save_channel(self.cfg, channel)
        await self.signin.cancel()
        self.restart_soon()
        return web.json_response({"ok": True})

    def not_while_importing(self):
        d = self.running
        if d and (d.busy or (d.active and d.active.stage == "importing")):
            raise Refused("A video is being imported right now. Try again in a minute.")

    def restart_soon(self):
        asyncio.get_running_loop().call_later(0.5, self.restart.set)      # after this answer is sent

    # ---------------- alerts

    async def connect(self, request):
        saved = self.cfg.get("connect") or {}
        out = {"link": self.cfg.get("link") or "", "triggers": notify.TRIGGERS}
        for k in notify.SERVICES:
            s = saved.get(k) or {}
            out[k] = {"on": bool(s.get("on")), "has_url": bool(s.get("url")),      # the address never leaves
                      "triggers": s.get("triggers", notify.DEFAULT_TRIGGERS)}
        d = saved.get("discord") or {}
        out["discord"].update(username=d.get("username", "Telegarr"), avatar=d.get("avatar", ""))
        return web.json_response(out)

    @staticmethod
    def discord_look(s):
        look = {"username": str(s.get("username") or "").strip(), "avatar": str(s.get("avatar") or "").strip()}
        problem = notify.look_problem(**look)
        if problem:
            raise Refused(f"Discord: {problem}.")
        return look

    def webhook(self, service, s):
        """The address typed in, or the saved one if the box was left empty."""
        name = notify.SERVICES[service][0]
        url = str(s.get("url") or "").strip()
        if not url:
            url = ((self.cfg.get("connect") or {}).get(service) or {}).get("url") or ""
            if not url:
                raise Refused(f"{name}: paste its webhook address.")
        elif not notify.valid_url(service, url):
            raise Refused(f"{name}: that isn't a {name} webhook address.")
        return url

    @staticmethod
    def link(value):
        link = str(value or "").strip().rstrip("/")
        if link and not re.fullmatch(r"https?://[^/\s?#@]+", link):
            raise Refused("The Telegarr address should look like http://192.0.2.10:8990.")
        return link

    async def test_connect(self, request):
        b = await body(request)
        service = b["service"]
        if service not in notify.SERVICES:
            raise ValueError("service")
        url, link = self.webhook(service, b), self.link(b.get("link"))
        event = {"event": "attention", "title": "Test from Telegarr", "video": "Example Movie (2024).mkv",
                 "message": "If you can read this, alerts work.", "app": "Radarr", "link": f"{link}/#attention" if link else ""}
        name = notify.SERVICES[service][0]
        look = self.discord_look(b) if service == "discord" else None
        try:
            await asyncio.to_thread(notify.post, service, url, event, look)
        except OSError as e:
            raise Refused(f"{name}: {e}.") from e
        return web.json_response({"message": f"Sent. Check {name}."})

    async def save_connect(self, request):
        b = await body(request)
        new = {}
        for k in notify.SERVICES:
            s = b[k]
            old = (self.cfg.get("connect") or {}).get(k) or {}
            triggers = [t for t in notify.TRIGGERS if t in s["triggers"]]
            typed = bool(str(s.get("url") or "").strip())
            url = self.webhook(k, s) if s.get("on") is True or typed else old.get("url", "")
            new[k] = {"on": s.get("on") is True, "url": url, "triggers": triggers}
        new["discord"].update(self.discord_look(b["discord"]))
        cfg = {**self.cfg, "connect": new, "link": self.link(b.get("link"))}
        write_private(CONFIG, cfg)
        self.cfg.update(cfg)
        log.info("Alert settings saved in the web UI")
        return web.json_response({"ok": True})

    # ---------------- system

    async def system(self, request):
        ok = bool(self.running) and self.running.client.is_connected()
        min_free = self.cfg.get("min_free_gb", 20) * 1024**3
        checks = [{"name": "Telegram", "ok": ok,
                   "detail": "Signed in, channel found" if ok else self.problem or "Not connected, trying again"}]
        if not self.apps:
            checks.append({"name": "Radarr and Sonarr", "ok": False, "detail": "Add one under Settings > Apps"})
        for app in self.apps:
            name = app.name
            try:
                detail, ok = f"Version {await asyncio.to_thread(check_app, app)}", True
            except ValueError as e:
                detail, ok = str(e), False
            checks.append({"app": app.id, "name": name, "ok": ok, "detail": detail})
            if await asyncio.to_thread(storage_ready, app.local_dir):
                free = (await asyncio.to_thread(shutil.disk_usage, app.local_dir)).free
                checks.append({"app": app.id, "name": f"{name} folder", "ok": free > min_free,
                               "detail": f"{free / 1024**3:,.0f} GB free. Downloads stop below "
                                         f"{min_free / 1024**3:,.0f} GB."})
            else:
                checks.append({"app": app.id, "name": f"{name} folder", "ok": False, "detail": f"{app.local_dir} isn't available"})
            if ok:
                try:
                    kept = await asyncio.to_thread(app.recycles)
                except (OSError, ValueError, AttributeError):
                    continue
                checks.append({"app": app.id, "name": f"{name} Recycling Bin", "ok": kept["bin"] or None, "detail":
                               (f"Replaced files are kept for {kept['days']} days" if kept["days"] else "Replaced files are kept")
                               if kept["bin"] else f"Replaced files are deleted for good. Set a Recycling Bin in {KINDS[app.kind]} "
                               "under Settings > Media Management, with Show Advanced on."})
        return web.json_response({"version": __version__, "checks": checks})

    # ---------------- logs

    async def events(self, request):
        q = request.query
        found, more = self.logs.page(q.get("level", ""), int(q.get("before", 0)))
        return web.json_response({"events": found, "more": more})

    async def clear_events(self, request):
        self.logs.clear()
        return web.json_response({"ok": True})

    async def log_files(self, request):
        updates = "updates" in request.query
        return web.json_response({"files": self.logs.listing(updates), "folder": str(self.logs.place(updates)[0])})

    async def log_file(self, request):
        name = request.match_info["name"]
        data = await asyncio.to_thread(self.logs.read, name, "updates" in request.query)
        if data is None:
            raise web.HTTPNotFound(reason="That log file is gone.")
        return web.Response(body=data, content_type="text/plain", charset="utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    async def delete_logs(self, request):
        await asyncio.to_thread(self.logs.delete, (await body(request)).get("updates") is True)
        return web.json_response({"ok": True})

    async def general(self, request):
        return web.json_response({"log_level": self.logs.level, "log_size": self.logs.size})

    async def save_general(self, request):
        b = await body(request)
        level, size = b["log_level"], b.get("log_size", self.logs.size)
        if level not in LEVELS:
            raise ValueError("log_level")
        if type(size) is not int or size not in SIZES:
            raise Refused(f"The log size is a whole number from {SIZES[0]} to {SIZES[-1]} MB.")
        self.store({**self.cfg, "log_level": level, "log_size": size})
        self.logs.set_level()
        return web.json_response({"ok": True})

    async def backup(self, request):
        """Has every key in it, so it takes the password again."""
        wrong = await self.wrong_password(request, (await body(request))["password"])
        if wrong:
            return wrong
        log.info("Settings backup downloaded in the web UI")
        return web.json_response(backup.make(self.cfg, (self.running.state if self.running else State()).d))

    async def restore(self, request):
        b = await body(request.clone(client_max_size=4 * 1024**2))
        d = self.running
        if d and (d.busy or d.active or d.pending or d.checking):
            raise Refused("Videos are still in the queue. Restore when it's empty.")
        try:
            new = backup.read(b)
        except backup.Broken as e:
            raise Refused(str(e)) from e
        cfg = {k: v for k, v in self.cfg.items() if k not in backup.KEEP}
        cfg.update(new["settings"])
        set_apps(cfg, new["apps"])
        state = d.state if d else State()
        backup.merge(state.d, new)
        self.store(cfg)
        state.save()
        self.logs.set_level()
        problems = []
        for app in self.apps:                        # the folders may be new to this Telegarr
            problem = await asyncio.to_thread(prepare_folder, app.local_dir)
            if problem:
                problems.append(f"{app.name} download folder: {problem}.")
        log.info("Settings restored from a backup")
        return web.json_response({"problems": problems})

    async def latest(self, request):
        found, why = await asyncio.to_thread(latest_version)
        return web.json_response({"latest": found, "why": why})


UI_KEY = web.AppKey("ui", UI)


def latest_version():
    """(the newest version on GitHub, None), or (None, why it couldn't be read)."""
    try:
        repo = REPO_FILE.read_text()
    except OSError:
        repo = ""
    mt = re.search(r"[:/]([\w.-]+/[\w.-]+?)(\.git)?\s*$", repo)
    name = mt[1] if mt else "SeZMehK/Telegarr"
    try:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{name}/main/VERSION", timeout=10) as r:
            found = r.read(50).decode().strip()
        return (found, None) if re.fullmatch(r"\d+\.\d+\.\d+", found) else (None, "GitHub's answer made no sense.")
    except urllib.error.HTTPError as e:
        # GitHub doesn't tell a private repository from one that doesn't exist
        return None, "This page can't look inside a private GitHub repository." if e.code == 404 else f"GitHub answered with error {e.code}."
    except (OSError, ValueError):
        return None, "Couldn't reach GitHub."


def make_app(drop, cfg, logs, restart=None, problem=""):
    app = web.Application(middlewares=[guard], client_max_size=64 * 1024)
    app[UI_KEY] = ui = UI(drop, cfg, logs, restart, problem)
    app.add_routes(ui.routes())
    return app


async def private_socket(app):
    try:
        runner = await open_socket(app[UI_KEY].signin)
    except OSError as e:
        log.warning("The private socket for 'telegarr signin' couldn't open: %s", e)
        yield
        return
    yield
    await runner.cleanup()


async def start_web(drop, cfg, logs, restart=None, problem=""):
    if not cfg.get("web_password"):
        log.warning("Web UI is off. To turn it on, set a password with: telegarr password")
        return None
    port = int(cfg.get("web_port", PORT))
    app = make_app(drop, cfg, logs, restart, problem)
    signin = app[UI_KEY].signin
    app.cleanup_ctx.append(private_socket)
    app.on_cleanup.append(lambda _: signin.drop())      # an unfinished sign-in doesn't outlive us
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError as e:
        log.error("Web UI couldn't start on port %d: %s", port, e)      # downloads still work
        await runner.cleanup()
        return None
    log.info("Web UI is on port %d", port)
    return runner
