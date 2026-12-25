"""Alerts to Discord and Home Assistant."""
import asyncio
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fakes import forward, real_sleep
from test_service import put
from webui import H

from telegarr import notify, web
from telegarr.notify import Notifier, payload, valid_url

SECRET = "https://discord.com/api/webhooks/123/very-secret"


@pytest.fixture
def hook(monkeypatch):
    """A webhook that records what it gets. Discord's address is pointed at it."""
    class Hook(BaseHTTPRequestHandler):
        got, answers = [], []

        def log_message(self, *a):
            pass

        def do_PATCH(self):
            Hook.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            code, answer = Hook.answers.pop(0) if Hook.answers else (200, {"id": "123", "avatar": "a1b2", "token": "very-secret"})
            data = json.dumps(answer).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            Hook.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            code = Hook.answers.pop(0) if Hook.answers else 204
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "http://127.0.0.1:1/")
            self.send_header("Content-Length", "0")
            self.end_headers()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = notify.post
    Hook.url = f"http://127.0.0.1:{server.server_port}/api/webhook/abc"
    monkeypatch.setattr(notify, "post", lambda s, url, e, look=None, poster=None: real(s, Hook.url if url == SECRET else url, e, look, poster))
    give = notify.give_logo
    monkeypatch.setattr(notify, "give_logo", lambda url: give(Hook.url if url == SECRET else url))
    yield Hook
    server.shutdown()


def event(**k):
    return {"event": "attention", "title": "Needs attention", "video": "A.mkv", "message": "why", "app": "Radarr", "link": "", **k}


def test_addresses():
    assert valid_url("discord", SECRET) and valid_url("discord", "https://ptb.discord.com/api/webhooks/1/a-b_c")
    assert valid_url("homeassistant", "http://ha.local:8123/api/webhook/abc-1")
    for bad in ("http://discord.com/api/webhooks/1/a", "https://discord.com.evil.example/api/webhooks/1/a",
                "https://discord.com/api/webhooks/1/a?x", "https://evil.example/discord.com/api/webhooks/1/a"):
        assert not valid_url("discord", bad)
    for bad in ("file:///api/webhook/a", "http://u@ha/api/webhook/a", "http://ha:8123/api/states"):
        assert not valid_url("homeassistant", bad)


def test_discord_message_cannot_ping_or_format():
    p = payload("discord", event(video="@everyone **x** [a](http://b)" + "y" * 5000))
    assert p["allowed_mentions"] == {"parse": []}
    text = p["embeds"][0]["description"]
    assert "\\*\\*x\\*\\*" in text and "\\[a\\]" in text and len(text) < 4096


def test_name_and_avatar():
    assert payload("discord", event())["username"] == "Telegarr"
    own = payload("discord", event(), {"username": "", "avatar": ""})
    assert "username" not in own and "avatar_url" not in own            # the webhook's own look
    p = payload("discord", event(), {"username": "Films", "avatar": "https://x.example/a.png"})
    assert p["username"] == "Films" and p["avatar_url"] == "https://x.example/a.png"
    for bad in (("x" * 81, ""), ("My Discord", ""), ("Films", "ftp://x/a.png"), ("Films", "not a link")):
        assert notify.look_problem(*bad)


def run(world, name, triggers):
    world.d.notifier = Notifier({"link": "http://t:8990", "connect": {
        "discord": {"on": True, "url": SECRET, "triggers": triggers},
        "homeassistant": {"on": False, "url": "http://127.0.0.1:1/api/webhook/x", "triggers": triggers}}})
    sent = []

    async def send(service, url, e, look, picture=None):
        sent.append((service, e))
    world.d.notifier.send = send
    forward(world, world.d, 11, name)
    return sent


@pytest.mark.parametrize("name,kind,page", [("Nope (2021).mkv", "attention", "attention"),
                                            ("Known 2024.mkv", "imported", "history")])
def test_events(ui, name, kind, page):
    sent = run(ui, name, list(notify.TRIGGERS))
    assert [(s, e["event"]) for s, e in sent] == [("discord", kind)]
    assert sent[0][1]["link"] == f"http://t:8990/#{page}"


def test_only_the_chosen_events(ui):
    assert run(ui, "Known 2024.mkv", ["attention", "failed"]) == []


def test_failed_download(ui):
    ui.tg.broken = 9
    assert [e["event"] for _, e in run(ui, "Known 2024.mkv", list(notify.TRIGGERS))] == ["failed"]


def test_retries_and_never_logs_the_address(hook, monkeypatch, caplog):
    real = asyncio.sleep
    monkeypatch.setattr(notify.asyncio, "sleep", lambda s: real(0))
    caplog.set_level("INFO")
    hook.answers[:] = [500]
    asyncio.run(Notifier({}).send("discord", SECRET, event()))
    assert len(hook.got) == 2 and not caplog.records
    hook.answers[:] = [404, 302, 404]
    asyncio.run(Notifier({}).send("discord", SECRET, event()))
    assert "doesn't exist any more" in caplog.text and "secret" not in caplog.text
    hook.got.clear()


def test_settings(ui, hook):
    async def steps(c):
        off = {"on": False, "url": "", "triggers": []}
        good = {"on": True, "url": SECRET, "triggers": ["attention", "nonsense"],
                "username": "Films", "avatar": "https://x.example/a.png"}

        async def save(discord, link="http://t:8990"):
            return await c.post("/api/connect", json={"discord": discord, "homeassistant": off, "link": link}, headers=H)
        assert (await (await c.get("/api/connect")).json())["discord"]["triggers"] == ["attention", "failed"]
        assert (await save({**good, "url": ""})).status == 400
        assert (await save({**good, "url": "https://example.com/x"})).status == 400
        assert (await save(good, "javascript:alert(1)")).status == 400
        assert (await save(good)).status == 200
        shown = await (await c.get("/api/connect")).json()
        assert "secret" not in json.dumps(shown) and shown["discord"] == {
            "on": True, "has_url": True, "triggers": ["attention"], "username": "Films", "avatar": "https://x.example/a.png",
            "logo": False}
        assert (await save({**good, "username": "discord"})).status == 400
        assert (await save({**good, "url": ""})).status == 200                    # an empty box keeps the saved address
        assert json.loads(web.CONFIG.read_text())["connect"]["discord"]["url"] == SECRET
        r = await c.post("/api/connect/test", json={"service": "discord", "url": "", "link": "http://t:8990"}, headers=H)
        assert (await r.json())["message"] == "Sent. Check Discord."
        assert hook.got[-1]["embeds"][0]["url"] == "http://t:8990/#attention"
        hook.answers[:] = [404]
        r = await c.post("/api/connect/test", json={"service": "discord", "url": "", "link": ""}, headers=H)
        assert r.status == 400 and "doesn't exist" in (await r.json())["error"]
    ui.run(steps)


POSTER = "https://image.tmdb.org/t/p/original/a.jpg"


def test_what_a_phone_shows(ui, hook):
    """A phone shows the message's own text. With a file attached it would only say "Sent an image"."""
    hook.got.clear()
    ui.radarr.movies[0]["images"] = ui.radarr.movies[2]["images"] = [{"coverType": "poster", "remoteUrl": POSTER}]
    ui.sonarr.series[0]["images"] = [{"coverType": "poster", "remoteUrl": "http://sonarr.local/a.jpg"}]
    both = list(notify.TRIGGERS)
    ui.d.notifier = Notifier({"connect": {"discord": {"on": True, "url": SECRET, "triggers": both},
                                          "homeassistant": {"on": True, "url": hook.url, "triggers": both}}})

    async def go():
        ui.d.wake, ui.d.asking = asyncio.Event(), asyncio.Lock()
        worker = asyncio.ensure_future(ui.d.worker())
        await ui.d.catch_up()
        while ui.d.queued or ui.d.notifier.tasks:
            await real_sleep(0.01)
        worker.cancel()
    put(ui, "Known 2024.mkv", "Has File (2020).mkv", "Nope (2021).mkv", "NoYear.mkv", "Real Show S01E09.mkv")
    asyncio.run(go())
    sent = {m["content"]: m["embeds"][0] for m in hook.got if "embeds" in m}
    assert sorted(sent) == [
        "Imported: Known (2024)",
        "NoYear: The name isn't recognised, and there's no year in it to go by.",
        "Nope isn't in Radarr yet.",
        "You already have Has File (2020). Telegarr never replaces a file by itself.",
        "You already have Real Show S01E09. Telegarr never replaces a file by itself."]
    small = {"url": "https://image.tmdb.org/t/p/w185/a.jpg"}
    assert {k[:20]: e.get("thumbnail") for k, e in sent.items()} == {
        "Imported: Known (202": small, "NoYear: The name isn": None, "Nope isn't in Radarr": None,
        "You already have Has": small, "You already have Rea": None}      # not an address on your own network
    home = [m for m in hook.got if "event" in m]
    assert len(home) == 5 and all("short" not in m and "poster" not in m for m in home)
    hook.got.clear()


def test_an_alert_comes_even_without_its_poster(hook, monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(notify.asyncio, "sleep", lambda s: real(0))
    hook.got.clear()
    hook.answers[:] = [400]
    asyncio.run(Notifier({}).send("discord", SECRET, event(), None, lambda: POSTER))
    assert "thumbnail" in hook.got[0]["embeds"][0] and "thumbnail" not in hook.got[1]["embeds"][0]
    hook.got.clear()


def test_logo(ui, hook):
    icon = "https://cdn.discordapp.com/avatars/123/a1b2.png"
    off = {"on": False, "url": "", "triggers": []}
    mine = {"on": True, "url": SECRET, "triggers": ["attention"], "username": "Telegarr", "avatar": ""}

    async def steps(c):
        async def send(path, **data):
            r = await c.post("/api/connect" + path, json=data, headers=H)
            return r.status, await r.json()

        def saved():
            return ui.cfg["connect"]["discord"]
        assert (await send("/logo"))[0] == 400                                 # no webhook yet
        await send("", discord=mine, homeassistant=off, link="")
        await send("/test", service="discord", **mine)
        assert "icon_url" not in hook.got[-1]["embeds"][0]["author"]
        for answer in ((404, {}), (200, {}), (200, []), (200, {"id": "1", "avatar": None}), (200, {"id": "../x", "avatar": "a"})):
            hook.answers[:] = [answer]
            assert (await send("/logo"))[0] == 400
        status, out = await send("/logo")
        assert status == 200 and "secret" not in json.dumps(out)
        kind, data = hook.got[-1]["avatar"].split(",")
        assert kind == "data:image/png;base64" and base64.b64decode(data) == notify.LOGO.read_bytes()
        assert saved()["icon"] == icon and saved()["url"] == SECRET
        assert (await (await c.get("/api/connect")).json())["discord"]["logo"] is True
        await send("", discord={**mine, "url": ""}, homeassistant=off, link="")        # stays after saving
        await send("/test", service="discord", **{**mine, "url": ""})
        assert hook.got[-1]["embeds"][0]["author"] == {"name": "Telegarr", "icon_url": icon}
        await send("", discord={**mine, "url": SECRET + "2"}, homeassistant=off, link="")
        assert "icon" not in saved()                                           # another webhook, another picture
    ui.run(steps)
    hook.got.clear()
