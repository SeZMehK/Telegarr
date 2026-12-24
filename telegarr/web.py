"""The web UI: a small JSON API and the files in static/. Off until a password is set."""
import asyncio
import logging
import re
import shutil
import time
import urllib.request
from pathlib import Path

from aiohttp import web
from telethon import utils

from . import __version__, notify
from .arr import Arr, HasFile, app_sees_folder, check_app, ep_label, search
from .auth import SESSION_DAYS, Sessions, check_password
from .config import CONFIG, write_private
from .service import Refused, make_arr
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
    except HasFile as e:
        response = bad(str(e), 409, replace=True)
    except (Refused, SignInError) as e:
        response = bad(str(e))
    except (KeyError, TypeError, ValueError) as e:
        log.info("Bad request to %s: %r", request.path, e)
        response = bad("That request didn't make sense.")
    except OSError as e:
        response = bad(f"That didn't work: {e}", 502)
    response.headers.update({
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                                   "img-src 'self'; connect-src 'self'; manifest-src 'self'; form-action 'self'; "
                                   "base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store" if request.path.startswith("/api/") else "no-cache"})
    return response


async def body(request):
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


class UI:
    def __init__(self, drop, cfg, buffer, restart=None, problem=""):
        self.running, self.cfg, self.buffer = drop, cfg, buffer      # drop is None until Telegram is set up
        self.restart, self.problem = restart or asyncio.Event(), problem
        self.signin, self.account = SignIn(cfg), None
        self.sessions = Sessions()
        self.login_lock = asyncio.Lock()   # one password check at a time: they are slow on purpose
        self.cache = {}

    @property
    def drop(self):
        if not self.running:
            raise Refused("Sign in to Telegram first, under Settings > Telegram.")
        return self.running

    @property
    def apps(self):
        return self.running.apps if self.running else {n: make_arr(self.cfg, n) for n in ("Radarr", "Sonarr")}

    def routes(self):
        return [web.post("/api/login", self.login), web.post("/api/logout", self.logout),
                web.get("/api/state", self.state), web.get("/api/system", self.system),
                web.get("/api/latest", self.latest),
                web.get("/api/settings", self.settings), web.post("/api/settings", self.save_settings),
                web.post("/api/settings/test", self.test_settings),
                web.get("/api/connect", self.connect), web.post("/api/connect", self.save_connect),
                web.post("/api/connect/test", self.test_connect),
                web.get("/api/telegram", self.telegram), web.post("/api/telegram/start", self.telegram_start),
                web.post("/api/telegram/cancel", self.telegram_cancel),
                web.post("/api/telegram/finish", self.telegram_finish),
                web.get("/api/telegram/channels", self.telegram_channels),
                web.post("/api/telegram/channel", self.telegram_channel),
                web.post("/api/cancel", self.cancel), web.post("/api/retry", self.retry),
                web.post("/api/dismiss", self.dismiss), web.post("/api/pick", self.pick),
                web.get("/api/movies", self.movies), web.get("/api/shows", self.shows),
                web.get("/api/episodes", self.episodes),
                web.get("/", self.page), web.static("/static", STATIC)]

    async def page(self, request):
        return web.FileResponse(STATIC / "index.html")

    # ---------------- sign-in

    async def login(self, request):
        address = request.remote or "?"
        password = (await body(request))["password"]
        async with self.login_lock:
            if self.sessions.blocked(address):
                return bad("Too many wrong passwords. Wait 15 minutes and try again.", 429)
            if not await asyncio.to_thread(check_password, str(password)[:1000], self.cfg["web_password"]):
                self.sessions.failed(address)
                log.info("Web UI: wrong password from %s", address)
                return bad("Wrong password.", 403)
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

    async def state(self, request):
        view = self.running.view() if self.running else {"active": None, "queue": [], "attention": [], "history": []}
        return web.json_response({**view, "channel": self.cfg.get("channel") or "", "version": __version__,
                                  "problem": self.problem,
                                  "connected": bool(self.running) and self.running.client.is_connected()})

    async def cancel(self, request):
        await self.drop.cancel(int((await body(request))["id"]))
        return web.json_response({"ok": True})

    async def retry(self, request):
        await self.drop.retry(int((await body(request))["id"]))
        return web.json_response({"ok": True})

    async def dismiss(self, request):
        self.drop.dismiss(int((await body(request))["id"]))
        return web.json_response({"ok": True})

    async def pick(self, request):
        b = await body(request)
        ids = (int(b["movie"]),) if "movie" in b else (int(b["show"]), int(b["episode"]))
        want = "Radarr" if "movie" in b else "Sonarr"
        if self.drop.entry(int(b["id"]))["app"] != want:
            raise Refused(f"That video isn't for {want}.")
        await self.drop.pick(int(b["id"]), ids, replace=b.get("replace") is True)
        return web.json_response({"ok": True})

    # ---------------- library

    async def library(self, name, path):
        """The full list is slow to fetch, so keep it for a minute."""
        app = self.apps[name]
        if not app:
            raise Refused(f"{name} isn't set up.")
        at, url, items = self.cache.get(path, (0, None, None))
        if time.monotonic() - at > 60 or url != app.url or items is None:
            items = await asyncio.to_thread(app.call, "GET", path)
            self.cache[path] = (time.monotonic(), app.url, items)
        return items

    async def movies(self, request):
        found = await asyncio.to_thread(search, await self.library("Radarr", "movie"), request.query.get("q", "")[:200])
        return web.json_response([{"id": m["id"], "title": m["title"], "year": m.get("year"),
                                   "has_file": bool(m.get("hasFile"))} for m in found])

    async def shows(self, request):
        found = await asyncio.to_thread(search, await self.library("Sonarr", "series"), request.query.get("q", "")[:200])
        return web.json_response([{"id": s["id"], "title": s["title"], "year": s.get("year")} for s in found])

    async def episodes(self, request):
        app = self.apps["Sonarr"]
        if not app:
            raise Refused("Sonarr isn't set up.")
        eps = await asyncio.to_thread(app.call, "GET", f"episode?seriesId={int(request.query['show'])}")
        eps.sort(key=lambda e: (e["seasonNumber"], e["episodeNumber"]), reverse=True)
        return web.json_response([{"id": e["id"], "label": ep_label([e]), "title": e.get("title") or "",
                                   "aired": e.get("airDate") or "", "has_file": bool(e.get("hasFile"))} for e in eps])

    # ---------------- settings

    async def settings(self, request):
        out = {"min_free_gb": self.cfg.get("min_free_gb", 20)}
        for k in ("radarr", "sonarr"):
            out[k] = {"on": bool(self.cfg.get(f"{k}_url")), "url": self.cfg.get(f"{k}_url") or "",
                      "has_key": bool(self.cfg.get(f"{k}_key")),      # the key itself never leaves
                      "local_dir": self.cfg.get(f"{k}_local_dir") or "", "app_dir": self.cfg.get(f"{k}_app_dir") or ""}
        return web.json_response(out)

    async def try_app(self, name, s):
        """Check the settings for one app. Returns (Arr, message) or raises Refused."""
        k = name.lower()
        url = str(s.get("url") or "").strip().rstrip("/")
        if "://" not in url:
            url = "http://" + url
        if not re.match(r"https?://[^/\s]+", url):
            raise Refused(f"{name}: enter its address, like http://192.0.2.10:7878.")
        key = str(s.get("key") or "").strip()
        if not key:
            # Never send the saved key to a new address
            if url != self.cfg.get(f"{k}_url") or not self.cfg.get(f"{k}_key"):
                raise Refused(f"{name}: enter the API key too, because the address is new.")
            key = self.cfg[f"{k}_key"]
        local = str(s.get("local_dir") or "").strip().rstrip("/")
        app = Arr(name, url, key, local, str(s.get("app_dir") or "").strip().rstrip("/"))
        try:
            version = await asyncio.to_thread(check_app, app)
        except ValueError as e:
            raise Refused(str(e)) from e
        problem = await asyncio.to_thread(prepare_folder, local)
        if problem:
            raise Refused(f"{name} download folder: {problem}")
        sees = await asyncio.to_thread(app_sees_folder, app)
        if sees is False:
            raise Refused(f"{name} {version} is connected, but it doesn't see {app.app_dir}.")
        return app, f"{name} {version} is connected" + (" and sees the folder." if sees else ".")

    async def test_settings(self, request):
        b = await body(request)
        if b["app"] not in ("Radarr", "Sonarr"):
            raise ValueError("app")
        _, message = await self.try_app(b["app"], b)
        return web.json_response({"message": message})

    async def save_settings(self, request):
        b = await body(request)
        new, free = dict(self.cfg), int(b["min_free_gb"])
        if not 0 <= free <= 100000:
            raise Refused("Free space to keep must be 0 or more.")
        new["min_free_gb"] = free
        for name in ("Radarr", "Sonarr"):
            k, s = name.lower(), b[name.lower()]
            if s.get("on"):
                app, _ = await self.try_app(name, s)
                new.update({f"{k}_url": app.url, f"{k}_key": app.key,
                            f"{k}_local_dir": app.local_dir, f"{k}_app_dir": app.app_dir})
            else:
                for f in ("url", "key", "local_dir", "app_dir"):
                    new.pop(f"{k}_{f}", None)
        if not (new.get("radarr_url") or new.get("sonarr_url")):
            raise Refused("Telegarr needs at least one of Radarr or Sonarr.")
        write_private(CONFIG, new)
        self.cfg.clear()
        self.cfg.update(new)
        if self.running:
            self.running.apps = {n: make_arr(new, n) for n in ("Radarr", "Sonarr")}
            self.running.min_free = free * 1024**3
        self.cache.clear()
        log.info("Settings saved in the web UI")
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
    def look(s):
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
        look = self.look(b) if service == "discord" else None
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
        new["discord"].update(self.look(b["discord"]))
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
        for name, app in self.apps.items():
            if not app:
                checks.append({"name": name, "ok": None, "detail": "Not set up"})
                continue
            try:
                detail, ok = f"Version {await asyncio.to_thread(check_app, app)}", True
            except ValueError as e:
                detail, ok = str(e), False
            checks.append({"name": name, "ok": ok, "detail": detail})
            if await asyncio.to_thread(storage_ready, app.local_dir):
                free = (await asyncio.to_thread(shutil.disk_usage, app.local_dir)).free
                checks.append({"name": f"{name} folder", "ok": free > min_free,
                               "detail": f"{free / 1024**3:,.0f} GB free. Downloads stop below "
                                         f"{min_free / 1024**3:,.0f} GB."})
            else:
                checks.append({"name": f"{name} folder", "ok": False, "detail": f"{app.local_dir} isn't available"})
        return web.json_response({"version": __version__, "checks": checks, "log": list(self.buffer.lines)})

    async def latest(self, request):
        return web.json_response({"latest": await asyncio.to_thread(latest_version)})


UI_KEY = web.AppKey("ui", UI)


def latest_version():
    """The newest version on GitHub, or None if it can't be read (as with a private repository)."""
    try:
        repo = REPO_FILE.read_text()
    except OSError:
        repo = ""
    mt = re.search(r"[:/]([\w.-]+/[\w.-]+?)(\.git)?\s*$", repo)
    name = mt[1] if mt else "SeZMehK/Telegarr"
    try:
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{name}/main/VERSION", timeout=10) as r:
            found = r.read(50).decode().strip()
        return found if re.fullmatch(r"\d+\.\d+\.\d+", found) else None
    except (OSError, ValueError):
        return None


def make_app(drop, cfg, buffer, restart=None, problem=""):
    app = web.Application(middlewares=[guard], client_max_size=64 * 1024)
    app[UI_KEY] = ui = UI(drop, cfg, buffer, restart, problem)
    app.add_routes(ui.routes())
    return app


async def private_socket(app):
    try:
        runner = await open_socket(app[UI_KEY].signin)
    except OSError as e:
        log.info("The private socket for 'telegarr signin' couldn't open: %s", e)
        yield
        return
    yield
    await runner.cleanup()


async def start_web(drop, cfg, buffer, restart=None, problem=""):
    if not cfg.get("web_password"):
        log.info("Web UI is off. To turn it on, set a password with: telegarr password")
        return None
    port = int(cfg.get("web_port", PORT))
    app = make_app(drop, cfg, buffer, restart, problem)
    signin = app[UI_KEY].signin
    app.cleanup_ctx.append(private_socket)
    app.on_cleanup.append(lambda _: signin.drop())      # an unfinished sign-in doesn't outlive us
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError as e:
        log.info("Web UI couldn't start on port %d: %s", port, e)      # downloads still work
        await runner.cleanup()
        return None
    log.info("Web UI is on port %d", port)
    return runner
