"""Signing in to Telegram from the web UI, switching channels, and running without Telegram."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from fakes import forward
from telethon.errors import PasswordHashInvalidError, SessionPasswordNeededError
from telethon.tl.types import Channel, PeerChannel
from telethon.utils import get_peer_id
from webui import PASSWORD, H, NSLog

from telegarr import auth, service, signin, telegram, web
from telegarr.auth import hash_password

HASH = "0123456789abcdef0123456789abcdef"


def channel(num, title, **k):
    return Channel(id=num, title=title, photo=None, date=None, creator=k.pop("creator", True), broadcast=True, **k)


def dialogs(*entities):
    async def iter_dialogs():
        for e in entities:
            yield NS(is_channel=True, is_group=bool(getattr(e, "megagroup", False)), name=e.title, entity=e)
    return iter_dialogs


class NewClient:
    """A Telegram that hasn't been signed in to yet."""

    def __init__(self, session, two_step=False):
        self.session, self.two_step = session, two_step
        self.scanned, self.log = asyncio.Event(), []
        self.iter_dialogs = dialogs(channel(1, "Films"), channel(2, "Public", username="pub"),
                                    channel(3, "Group", megagroup=True), channel(4, "Not mine", creator=False))

    async def connect(self):
        signin.files(self.session)[0].write_text("new login")

    async def qr_login(self):
        client = self

        class QR:
            url, made = "tg://login?token=one", 1

            async def wait(self, timeout):
                try:
                    await asyncio.wait_for(client.scanned.wait(), 0.05)
                except asyncio.TimeoutError:
                    raise asyncio.TimeoutError from None
                if client.two_step:
                    raise SessionPasswordNeededError(None)

            async def recreate(self):
                self.made += 1
                self.url = f"tg://login?token={self.made}"
        return QR()

    async def sign_in(self, password):
        if password != "two step":
            raise PasswordHashInvalidError(None)

    async def get_me(self):
        return NS(first_name="Sam")

    async def __call__(self, request):
        self.log.append(request.title)
        return NS(chats=[channel(9, request.title)])

    async def log_out(self):
        self.log.append("log out")

    async def disconnect(self):
        self.log.append("disconnect")


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """The web UI of an install that only has a password."""
    monkeypatch.setattr(auth, "SESSIONS", tmp_path / "sessions.json")
    monkeypatch.setattr(web, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(signin, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(signin, "NEW", tmp_path / "telegram-new")
    monkeypatch.setattr(signin, "SESSION", tmp_path / "telegram")
    monkeypatch.setattr(signin, "SOCKET", tmp_path / "s.sock")
    w = NS(root=tmp_path, cfg={"web_password": hash_password(PASSWORD)}, clients=[], two_step=False)

    def make(api, session):
        w.clients.append(NewClient(session, w.two_step))
        return w.clients[-1]
    monkeypatch.setattr(signin, "make_client", make)

    def run(steps):
        from aiohttp.test_utils import TestClient, TestServer

        async def go():
            w.restart = asyncio.Event()
            app = web.make_app(None, w.cfg, NSLog(), w.restart, "Telegram isn't set up yet.")
            w.signin = app[web.UI_KEY].signin
            async with TestClient(TestServer(app)) as c:
                await c.post("/api/login", json={"username": "admin", "password": PASSWORD}, headers=H)

                async def post(path, **data):
                    r = await c.post("/api/" + path, json=data, headers=H)
                    return r.status, await r.json()

                async def stage(want):
                    for _ in range(200):
                        v = await (await c.get("/api/telegram")).json()
                        if v["stage"] == want:
                            return v
                        await asyncio.sleep(0.01)
                    raise AssertionError(v)
                await steps(c, post, stage)
        asyncio.run(go())
    w.run = run
    return w


def test_web_ui_works_without_telegram(fresh):
    async def steps(c, post, stage):
        s = await (await c.get("/api/state")).json()
        assert s["problem"] and not s["connected"] and s["queue"] == []
        assert (await c.get("/api/system")).status == 200 and (await c.get("/api/settings")).status == 200
        code, out = await post("retry", id=1)
        assert code == 400 and "Sign in to Telegram" in out["error"]
    fresh.run(steps)


def test_sign_in(fresh):
    async def steps(c, post, stage):
        for bad in ({}, {"api_id": "x", "api_hash": HASH}, {"api_id": "1", "api_hash": "short"}):
            assert (await post("telegram/start", **bad))[0] == 400
        assert (await post("telegram/finish", id=1))[0] == 400
        assert (await post("telegram/start", api_id="123", api_hash=HASH))[0] == 200
        first = await stage("scan")
        assert len(first["qr"]) >= 21 and HASH not in json.dumps(first)
        await asyncio.sleep(0.15)
        assert (await stage("scan"))["qr"] != first["qr"]                    # an expired code is replaced
        fresh.clients[0].scanned.set()
        v = await stage("channel")
        assert v["name"] == "Sam" and [x["title"] for x in v["channels"]] == ["Films"]   # only private ones of yours
        assert (await post("telegram/finish", id=999))[0] == 400
        assert "channel" not in fresh.cfg
        assert (await post("telegram/finish", id=v["channels"][0]["id"]))[0] == 200
        await asyncio.wait_for(fresh.restart.wait(), 3)
    fresh.run(steps)
    saved = json.loads((fresh.root / "config.json").read_text())
    assert (saved["api_id"], saved["api_hash"], saved["channel"]) == ("123", HASH, "Films")
    assert saved["channel_id"] == get_peer_id(PeerChannel(1)) and "log out" not in fresh.clients[0].log
    (fresh.root / "telegram.session").write_text("old login")
    signin.install_new()
    assert (fresh.root / "telegram.session").read_text() == "new login"
    assert not (fresh.root / "telegram-new.session").exists()


def test_two_step_password_only_through_the_private_socket(fresh, monkeypatch, capsys):
    fresh.two_step = True
    answers = iter(["wrong", "two step"])
    monkeypatch.setattr("getpass.getpass", lambda _: next(answers))

    async def steps(c, post, stage):
        runner = await signin.open_socket(fresh.signin)
        with pytest.raises(SystemExit):
            await signin.terminal()                                          # nothing is waiting yet
        await post("telegram/start", api_id="123", api_hash=HASH)
        fresh.clients[0].scanned.set()
        await stage("password")
        assert (await c.post("/api/telegram/password", json={"password": "two step"}, headers=H)).status in (404, 405)
        await signin.terminal()
        assert (await stage("channel"))["name"] == "Sam"
        await runner.cleanup()
    fresh.run(steps)
    out = capsys.readouterr().out
    assert "password is wrong" in out and "Signed in as Sam" in out and "two step" not in out


def test_cancel_leaves_nothing_behind(fresh):
    async def steps(c, post, stage):
        await post("telegram/start", api_id="123", api_hash=HASH)
        fresh.clients[0].scanned.set()
        await stage("channel")
        await post("telegram/cancel")
        assert (await stage(None))["stage"] is None
    fresh.run(steps)
    assert "log out" in fresh.clients[0].log and not (fresh.root / "telegram-new.session").exists()
    assert "api_id" not in fresh.cfg


def test_unfinished_sign_in_is_dropped(fresh, monkeypatch):
    monkeypatch.setattr(signin, "GIVE_UP", 0.1)

    async def steps(c, post, stage):
        await post("telegram/start", api_id="123", api_hash=HASH)
        await asyncio.sleep(0.4)
        assert "too long" in (await stage(None))["error"]
    fresh.run(steps)


def test_make_a_channel(fresh):
    async def steps(c, post, stage):
        await post("telegram/start", api_id="123", api_hash=HASH)
        fresh.clients[0].scanned.set()
        await stage("channel")
        assert (await post("telegram/finish", create="  "))[0] == 400
        assert (await post("telegram/finish", create="My  drop"))[0] == 200
    fresh.run(steps)
    assert fresh.cfg["channel"] == "My drop"


def test_switch_channel(ui, monkeypatch):
    monkeypatch.setattr(signin, "CONFIG", ui.root / "config.json")
    ui.tg.iter_dialogs = dialogs(channel(1, "Films"), channel(5, "More films"))

    async def steps(c):
        got = await (await c.get("/api/telegram/channels")).json()
        assert [x["title"] for x in got] == ["Films", "More films"]
        ui.d.busy.add(1)
        r = await c.post("/api/telegram/channel", json={"id": got[1]["id"]}, headers=H)
        assert r.status == 400 and "imported right now" in (await r.json())["error"]
        ui.d.busy.clear()
        assert (await c.post("/api/telegram/channel", json={"id": got[1]["id"]}, headers=H)).status == 200
    ui.run(steps)
    assert ui.cfg["channel"] == "More films"
    forward(ui, ui.d, 11, "Known 2024.mkv")


def test_find_channel():
    async def go():
        c = NS(iter_dialogs=dialogs(channel(1, "Renamed"), channel(2, "Films"), channel(3, "Films", username="public")))
        assert (await telegram.find_channel(c, "Films", get_peer_id(PeerChannel(1)))).title == "Renamed"
        assert (await telegram.find_channel(c, "Films")).id == 2
        with pytest.raises(telegram.NotReady):
            await telegram.find_channel(c, "Films", get_peer_id(PeerChannel(77)))
    asyncio.run(go())


def test_run_restarts_after_a_sign_in(fresh, monkeypatch):
    """The whole service: starts with only a password, and asks to be started again once signed in."""
    monkeypatch.setattr(service, "load_config", lambda: {**fresh.cfg, "web_port": 0})
    seen = {}
    real = web.make_app

    def make_app(*a):
        seen["app"] = real(*a)
        seen["restart"] = a[3]
        return seen["app"]
    monkeypatch.setattr(web, "make_app", make_app)

    async def go():
        t = asyncio.ensure_future(service.run())
        while "restart" not in seen or not signin.SOCKET.exists():
            await asyncio.sleep(0.01)
        (fresh.root / "telegram-new.session").write_text("new login")
        seen["app"][web.UI_KEY].signin.stage = "done"
        seen["restart"].set()
        return await asyncio.wait_for(t, 5)
    assert asyncio.run(go()) is True
    assert (fresh.root / "telegram.session").read_text() == "new login"


def test_run_without_telegram_or_web_ui(monkeypatch):
    monkeypatch.setattr(service, "load_config", dict)
    with pytest.raises(SystemExit, match="telegarr setup"):
        asyncio.run(service.run())
