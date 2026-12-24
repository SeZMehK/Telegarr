"""The web UI's API: sign-in, protection, and everything a person can do there."""
import asyncio
import json
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer
from fakes import forward

from telegarr import auth, setup, web
from telegarr.auth import check_password, hash_password

PASSWORD = "correct horse"
H = {"X-Telegarr": "1"}


@pytest.fixture
def ui(world, monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "SESSIONS", tmp_path / "sessions.json")
    monkeypatch.setattr(web, "CONFIG", tmp_path / "config.json")
    world.tg.is_connected = lambda: True
    world.cfg = {"channel": "Films", "web_password": hash_password(PASSWORD), "min_free_gb": 0}
    for k, d in (("radarr", "movies"), ("sonarr", "tv")):
        world.cfg.update({f"{k}_url": world.url, f"{k}_key": "secret-key",
                          f"{k}_local_dir": str(tmp_path / d), f"{k}_app_dir": f"/app/{d}"})
    d = world.drop()

    def run(steps, sign_in=True):
        async def go():
            buffer = NSLog()
            async with TestClient(TestServer(web.make_app(d, world.cfg, buffer))) as c:
                if sign_in:
                    assert (await c.post("/api/login", json={"password": PASSWORD}, headers=H)).status == 200
                await steps(c)
        asyncio.run(go())
    world.run, world.d = run, d
    return world


class NSLog(logging.Handler):
    lines = ()


async def settle(d):
    while d.busy:
        await asyncio.sleep(0.01)


def test_password_hash():
    stored = hash_password(PASSWORD)
    assert PASSWORD not in stored and check_password(PASSWORD, stored) and not check_password("x", stored)
    assert hash_password(PASSWORD) != stored


def test_everything_needs_a_sign_in(ui):
    async def steps(c):
        for r in web.UI(ui.d, ui.cfg, NSLog()).routes():
            if str(r.path).startswith("/api/") and r.path != "/api/login":
                got = await c.request(r.method, r.path, headers=H, json={} if r.method == "POST" else None)
                assert got.status == 401, r.path
        page = await c.get("/")
        assert page.status == 200 and "script-src 'self'" in page.headers["Content-Security-Policy"]
        assert (await c.get("/static/app.js")).status == 200
        assert (await c.get("/static/../config.py")).status == 404
    ui.run(steps, sign_in=False)


def test_requests_from_other_sites_are_refused(ui):
    async def steps(c):
        assert (await c.post("/api/dismiss", json={"id": 1})).status == 403
    ui.run(steps)


def test_wrong_passwords_are_limited(ui):
    async def steps(c):
        for _ in range(auth.MAX_FAILURES):
            assert (await c.post("/api/login", json={"password": "nope"}, headers=H)).status == 403
        assert (await c.post("/api/login", json={"password": PASSWORD}, headers=H)).status == 429
    ui.run(steps, sign_in=False)


def test_sessions(ui):
    async def steps(c):
        cookie = next(iter(c.session.cookie_jar))
        assert cookie["httponly"] and cookie["samesite"] == "Strict"
        assert cookie.value not in auth.SESSIONS.read_text()
        assert auth.Sessions().valid(cookie.value)                    # still signed in after a restart
        await c.post("/api/logout", json={}, headers=H)
        assert not auth.Sessions().valid(cookie.value)
    ui.run(steps)


def test_pick_a_movie(ui):
    forward(ui, ui.d, 11, "Nope (2021).mkv")

    async def steps(c):
        found = await (await c.get("/api/movies?q=adv")).json()
        assert found == [{"id": 2, "title": "Adventures", "year": 2026, "has_file": False}]
        assert (await c.post("/api/pick", json={"id": 11, "movie": 2}, headers=H)).status == 200
        await settle(ui.d)
        s = await (await c.get("/api/state")).json()
        assert s["attention"] == [] and s["history"][0]["title"] == "Adventures (2026)"
        assert s["history"][0]["how"] == "You picked it"
    ui.run(steps)
    assert ui.imports[0]["files"][0]["movieId"] == 2
    assert ui.tg.last(11) == "Imported: Adventures (2026) (you picked it)"


def test_replacing_needs_a_clear_yes(ui):
    forward(ui, ui.d, 11, "Has File (2020).mkv")

    async def steps(c):
        r = await c.post("/api/pick", json={"id": 11, "movie": 3}, headers=H)
        assert r.status == 409 and (await r.json())["replace"] is True
        r = await c.post("/api/pick", json={"id": 11, "movie": 3, "replace": "yes"}, headers=H)
        assert r.status == 409 and ui.imports == []
        assert (await c.post("/api/pick", json={"id": 11, "movie": 3, "replace": True}, headers=H)).status == 200
        await settle(ui.d)
    ui.run(steps)
    assert [(f["movieId"], f["path"]) for f in ui.imports[0]["files"]] == [
        (3, "/app/movies/Has File (2020)/Has File (2020).mkv")]


def test_pick_an_episode(ui):
    forward(ui, ui.d, 11, "Other Thing S01E01.mkv")

    async def steps(c):
        assert (await (await c.get("/api/shows?q=real")).json())[0]["id"] == 5
        eps = await (await c.get("/api/episodes?show=5")).json()
        assert [(e["label"], e["has_file"]) for e in eps] == [("S01E09", True), ("S01E05", False)]
        assert (await c.post("/api/pick", json={"id": 11, "movie": 1}, headers=H)).status == 400
        assert (await c.post("/api/pick", json={"id": 11, "show": 5, "episode": 7}, headers=H)).status == 200
        await settle(ui.d)
    ui.run(steps)
    assert [(f["episodeIds"], f["path"]) for f in ui.imports[0]["files"]] == [
        ([7], "/app/tv/Other Thing S01E01/Other Thing S01E01.mkv")]


def test_retry_and_dismiss(ui):
    forward(ui, ui.d, 11, "Nope (2021).mkv")

    async def steps(c):
        assert (await c.post("/api/retry", json={"id": 11}, headers=H)).status == 200
        assert [j.id for j in ui.d.pending] == [11]
    ui.run(steps)
    forward(ui, ui.d, 12, "Known 2024.mkv")
    assert ui.tg.downloads == 2                                      # the retry reused its download

    async def dismiss(c):
        assert (await c.post("/api/dismiss", json={"id": 11}, headers=H)).status == 200
        assert (await c.post("/api/dismiss", json={"id": 11}, headers=H)).status == 400
    ui.run(dismiss)
    assert (ui.root / "movies/Nope (2021)/Nope (2021).mkv").exists()


def test_settings(ui):
    async def steps(c):
        s = await (await c.get("/api/settings")).json()
        assert "secret-key" not in json.dumps(s) and s["radarr"]["has_key"]
        off = {"on": False}
        good = {**s["radarr"], "key": ""}
        r = await c.post("/api/settings/test", json={"app": "Radarr", **good}, headers=H)
        assert (await r.json())["message"] == "Radarr 6 is connected and sees the folder."
        # The saved key is never sent to a new address
        moved = {**good, "url": "http://127.0.0.1:9"}
        r = await c.post("/api/settings/test", json={"app": "Radarr", **moved}, headers=H)
        assert r.status == 400 and "API key" in (await r.json())["error"]
        for url in ("file:///etc/passwd", "http://"):
            assert (await c.post("/api/settings/test", json={"app": "Radarr", **good, "url": url, "key": "k"}, headers=H)).status == 400
        assert (await c.post("/api/settings", json={"radarr": off, "sonarr": off, "min_free_gb": 5}, headers=H)).status == 400
        assert (await c.post("/api/settings", json={"radarr": good, "sonarr": off, "min_free_gb": 5}, headers=H)).status == 200
        assert ui.d.apps["Sonarr"] is None and ui.d.min_free == 5 * 1024**3
        saved = json.loads(web.CONFIG.read_text())
        assert saved["radarr_key"] == "secret-key" and "sonarr_url" not in saved and saved["web_password"]
        assert oct(web.CONFIG.stat().st_mode)[-3:] == "600"
        r = await (await c.get("/api/system")).json()
        assert {x["name"]: x["ok"] for x in r["checks"]}["Radarr"] is True
    ui.run(steps)


def test_choosing_a_password(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "SESSIONS", tmp_path / "s.json")
    answers = iter(["short", PASSWORD, "different", PASSWORD, PASSWORD])
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: next(answers))
    cfg = {}
    setup.ask_password(cfg)
    assert check_password(PASSWORD, cfg["web_password"])


def test_off_without_a_password(ui):
    assert asyncio.run(web.start_web(ui.d, {"channel": "Films"}, NSLog())) is None
