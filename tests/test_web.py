"""The web UI's API: sign-in, protection, and everything a person can do there."""
import asyncio
import json
import re

from fakes import forward, real_sleep
from webui import PASSWORD, H, NSLog

from telegarr import auth, service, setup, web
from telegarr.auth import check_password, hash_password


async def settle(d):
    """Let everything in the queue finish."""
    d.wake = asyncio.Event()
    worker = asyncio.ensure_future(d.worker())
    while d.busy or d.queued:
        await real_sleep(0.01)
    worker.cancel()


async def post(c, path, **data):
    r = await c.post("/api/" + path, json=data, headers=H)
    return r.status, await r.json()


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
        page = await (await c.get("/")).text()                         # the theme is set before the styles load
        assert 0 < page.index("/static/theme.js") < page.index("/static/app.css")
        assert (await c.get("/static/theme.js")).status == 200
        assert (await c.get("/static/../config.py")).status == 404
    ui.run(steps, sign_in=False)


def test_requests_from_other_sites_are_refused(ui):
    async def steps(c):
        assert (await c.post("/api/dismiss", json={"id": 1})).status == 403
    ui.run(steps)


def test_wrong_passwords_are_limited(ui):
    async def steps(c):
        for _ in range(auth.MAX_FAILURES):
            assert (await c.post("/api/login", json={"username": "admin", "password": "nope"}, headers=H)).status == 403
        assert (await c.post("/api/login", json={"username": "admin", "password": PASSWORD}, headers=H)).status == 429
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
        found = await (await c.get("/api/library?app=radarr&q=adv")).json()
        assert found == [{"id": 2, "title": "Adventures", "year": 2026, "has_file": False}]
        assert (await c.get("/api/library?app=gone")).status == 400
        for wrong in ({"app": "sonarr", "movie": 2}, {"app": "radarr", "show": 5, "episodes": [7]},
                      {"app": "sonarr", "show": 5, "episodes": []}, {"app": "gone", "movie": 2}):
            assert (await post(c, "pick", id=11, **wrong))[0] == 400
        assert await post(c, "pick", id=11, app="radarr", movie=2) == (200, {"label": "Adventures (2026)", "queued": True})
        assert (await post(c, "pick", id=11, app="radarr", movie=2))[0] == 400      # only once
        await settle(ui.d)
        s = await (await c.get("/api/state")).json()
        assert s["attention"] == [] and s["history"][0]["title"] == "Adventures (2026)"
        assert s["history"][0]["how"] == "You picked it"
    ui.run(steps)
    assert ui.imports[0]["files"][0]["movieId"] == 2 and ui.tg.downloads == 1
    assert ui.tg.last(11) == "Imported: Adventures (2026) (you picked it)"


def test_download_again(ui):
    forward(ui, ui.d, 11, "Nope (2021).mkv")

    async def steps(c):
        await post(c, "dismiss", ids=[11])
        x = (await (await c.get("/api/state")).json())["history"][0]
        assert (x["title"], x["result"]) == ("Nope (2021)", "dismissed")
        for wrong in ({}, {"at": "x", "title": []}, {"at": x["at"], "title": "Other"}):
            assert (await post(c, "again", **wrong))[0] == 400
        assert await post(c, "again", at=x["at"], title=x["title"]) == (200, {"ok": True})
        await settle(ui.d)
        s = await (await c.get("/api/state")).json()
        assert [a["reason"] for a in s["attention"]] == ["missing"]
        assert (await post(c, "again", at=x["at"], title=x["title"]))[0] == 400     # it's already waiting
    ui.run(steps)


def test_state_is_sent_compressed(ui):
    async def steps(c):
        r = await c.get("/api/state", headers={"Accept-Encoding": "gzip"})
        assert r.headers["Content-Encoding"] == "gzip" and "history" in await r.json()
    ui.run(steps)


def test_how_much_history_to_keep(ui):
    ui.d.state.d["history"] = [{"title": str(i), "app": "Radarr", "kind": "radarr", "how": "x", "file": "x", "at": 1000 - i} for i in range(300)]

    async def steps(c):
        async def look(have=""):
            return await (await c.get("/api/state", params={"have": have})).json()
        s = await look()
        assert s["keep"] == 500 and len(s["history"]) == 300 and "history" not in await look(s["history_id"])
        assert await post(c, "keep", count=1000) == (200, {"removed": 0})
        assert await post(c, "keep", count=237) == (200, {"removed": 63})
        now = await look(s["history_id"])                              # it changed, so it is sent again
        assert [x["title"] for x in now["history"]] == [str(i) for i in range(237)] and now["keep"] == 237
        assert await post(c, "keep", count=0) == (400, {"error": "Enter a whole number from 1 to 5,000."})
        for wrong in ({}, {"count": -1}, {"count": 5001}, {"count": "250"}, {"count": 250.5}, {"count": True}, {"count": [250]}):
            assert (await post(c, "keep", **wrong))[0] == 400
    ui.run(steps)
    assert type(ui.d.state)().d["keep"] == 237                         # after a restart too


def test_replacing_needs_a_clear_yes(ui):
    forward(ui, ui.d, 11, "Has File (2020).mkv")

    async def steps(c):
        status, out = await post(c, "pick", id=11, app="radarr", movie=3)
        assert status == 409 and out["match"]["current"] == "WEBDL-720p, 1.50 GB"
        assert (await post(c, "pick", id=11, app="radarr", movie=3, replace="yes"))[0] == 409
        assert ui.imports == [] and ui.tg.downloads == 0
        assert (await post(c, "pick", id=11, app="radarr", movie=3, replace=True))[0] == 200
        await settle(ui.d)
    ui.run(steps)
    assert [(f["movieId"], f["path"]) for f in ui.imports[0]["files"]] == [
        (3, "/app/movies/Has File (2020)/Has File (2020).mkv")]


def test_pick_an_episode(ui):
    forward(ui, ui.d, 11, "Other Thing S01E01.mkv")

    async def steps(c):
        assert (await (await c.get("/api/library?app=sonarr&q=real")).json())[0]["id"] == 5
        eps = await (await c.get("/api/episodes?app=sonarr&show=5")).json()
        assert [(e["label"], e["has_file"]) for e in eps] == [("S01E09", True), ("S01E05", False)]
        assert (await post(c, "pick", id=11, app="sonarr", show=5, episodes=[7]))[0] == 200
        await settle(ui.d)
    ui.run(steps)
    assert [(f["episodeIds"], f["path"]) for f in ui.imports[0]["files"]] == [
        ([7], "/app/tv/Other Thing S01E01/Other Thing S01E01.mkv")]


def test_an_episode_must_belong_to_the_show(ui):
    ui.sonarr.series.append({"id": 6, "title": "Second", "year": 2020})
    forward(ui, ui.d, 11, "Other Thing S01E01.mkv")

    async def steps(c):
        status, out = await post(c, "pick", id=11, app="sonarr", show=6, episodes=[7])
        assert status == 400 and "another show" in out["error"]
    ui.run(steps)


def test_add_a_movie(ui):
    forward(ui, ui.d, 11, "Nope (2021) 1080p.mkv")

    async def steps(c):
        found = await (await c.get("/api/lookup?app=radarr&q=nope")).json()
        assert [(m["key"], m["title"], m["in_library"]) for m in found] == [(77, "Nope", None)]
        have = await (await c.get("/api/choices?app=radarr")).json()
        assert [f["path"] for f in have["folders"]] == ["/media/One", "/media/Two"]
        add = {"id": 11, "app": "radarr", "key": 77, "folder": "/media/Two", "profile": 4}
        assert (await post(c, "add", **{**add, "folder": "/etc"}))[0] == 400
        assert (await post(c, "add", **{**add, "id": 99}))[0] == 400 and ui.radarr.added == []
        assert await post(c, "add", **add) == (200, {"label": "Nope (2021)", "queued": True})
        await settle(ui.d)
        assert (await (await c.get("/api/lookup?app=radarr&q=nope")).json())[0]["in_library"]
    ui.run(steps)
    assert ui.radarr.added[0]["rootFolderPath"] == "/media/Two" and ui.tg.last(11).startswith("Imported: Nope (2021)")


def test_add_a_show(ui):
    forward(ui, ui.d, 11, "Other Thing S01E02.mkv")
    forward(ui, ui.d, 12, "Other Thing S07E07.mkv")

    async def steps(c):
        add = {"app": "sonarr", "key": 88, "folder": "/media/One", "profile": 4}
        assert (await post(c, "add", id=11, **add))[1]["label"] == "Other Thing S01E02"
        status, out = await post(c, "add", id=12, **add)                 # added already, episode unknown
        assert status == 200 and out == {"show": 51, "ready": True}
        await settle(ui.d)
    ui.run(steps)
    assert len(ui.sonarr.added) == 1 and ui.imports[0]["files"][0]["episodeIds"] == [92]


def test_retry_and_dismiss(ui):
    forward(ui, ui.d, 11, "Known Reject 2024.mkv")

    async def steps(c):
        assert (await c.post("/api/retry", json={"id": 11}, headers=H)).status == 200
        await settle(ui.d)
    ui.run(steps)
    forward(ui, ui.d, 12, "Known 2024.mkv")
    assert ui.tg.downloads == 2                                      # the retry reused its download

    async def dismiss(c):
        assert (await c.post("/api/dismiss", json={"id": 11}, headers=H)).status == 200
        assert (await c.post("/api/dismiss", json={"id": 11}, headers=H)).status == 400
    ui.run(dismiss)
    assert (ui.root / "movies/Known Reject 2024/Known Reject 2024.mkv").exists()


def test_settings(ui):
    async def steps(c):
        s = await (await c.get("/api/settings")).json()
        assert "secret-key" not in json.dumps(s) and [a["id"] for a in s["apps"]] == ["radarr", "sonarr"]
        old = {**s["apps"][0], "key": ""}
        assert (await post(c, "apps/test", **old))[1]["message"] == "Radarr 6 is connected and sees the folder."
        status, out = await post(c, "apps", **{**old, "app_dir": "/media/One/"})
        assert status == 400 and "library folders" in out["error"]     # it would mix with the library
        # The saved key is never sent to a new address, nor taken over by a new app
        for change in ({"url": "http://127.0.0.1:9"}, {"id": None, "name": "New"}):
            status, out = await post(c, "apps/test", **{**old, **change})
            assert status == 400 and "API key" in out["error"]
        for url in ("file:///etc/passwd", "http://"):
            assert (await post(c, "apps/test", **{**old, "url": url, "key": "k"}))[0] == 400
        assert "not Sonarr" in (await post(c, "apps/test", **{**old, "id": None, "kind": "sonarr", "name": "x", "key": "k"}))[1]["error"]
        assert (await post(c, "settings", min_free_gb=-1))[0] == 400
        assert (await post(c, "settings", min_free_gb=5))[0] == 200 and ui.d.min_free == 5 * 1024**3
        saved = json.loads(web.CONFIG.read_text())
        assert saved["radarr_key"] == "secret-key" and saved["web_password"]
        assert oct(web.CONFIG.stat().st_mode)[-3:] == "600"
        r = await (await c.get("/api/system")).json()
        assert {x["name"]: x["ok"] for x in r["checks"]}["Radarr"] is True
    ui.run(steps)


def test_several_apps(ui):
    more = ui.start("radarr", "extra")

    async def steps(c):
        new = {"kind": "radarr", "name": "Radarr", "url": more.url, "key": "other-key",
               "local_dir": str(ui.root / "extra"), "app_dir": "/app/extra"}
        assert "already have one called" in (await post(c, "apps", **new))[1]["error"]
        assert (await post(c, "apps", **{**new, "name": "Radarr 4K"}))[0] == 200
        saved = json.loads(web.CONFIG.read_text())
        assert [a["name"] for a in saved["apps"]] == ["Radarr", "Sonarr", "Radarr 4K"]
        assert saved["radarr_key"] == "secret-key"                     # an older version still finds the first
        extra = saved["apps"][2]["id"]
        assert extra not in ("radarr", "sonarr") and [a.id for a in ui.d.apps] == ["radarr", "sonarr", extra]
        await post(c, "apps", id=extra, name="Four K", url=more.url, key="", local_dir=new["local_dir"], app_dir="/app/extra")
        state = await (await c.get("/api/state")).json()
        assert {k: v for k, v in state["apps"][2].items() if k != "ok"} == {"id": extra, "name": "Four K", "kind": "radarr"}
        ui.d.pending.append(service.Job(1, "x", ".mkv", 1, {"app": extra}))
        assert (await post(c, "apps/delete", id=extra))[0] == 400      # still in use
        ui.d.pending.clear()
        assert (await post(c, "apps/delete", id=extra))[0] == 200 and len(ui.d.apps) == 2
        assert (await post(c, "apps/delete", id=extra))[0] == 400
    ui.run(steps)


def test_which_apps_answer(ui, monkeypatch):
    asked = []
    real = web.check_app
    monkeypatch.setattr(web, "check_app", lambda app: asked.append(app.id) or real(app))

    async def steps(c):
        async def seen(want):
            for _ in range(300):
                got = {a["id"]: a["ok"] for a in (await (await c.get("/api/state")).json())["apps"]}
                if got == want:
                    return True
                await real_sleep(0.01)
            return got
        assert {a["ok"] for a in (await (await c.get("/api/state")).json())["apps"]} == {None}     # it doesn't wait for them
        assert await seen({"radarr": True, "sonarr": True}) is True
        assert sorted(asked) == ["radarr", "sonarr"]                  # not again with every look at the page
        ui.d.apps[1].url = "http://127.0.0.1:9"
        c.app[web.UI_KEY].checked -= 61
        assert await seen({"radarr": True, "sonarr": False}) is True
        checks = (await (await c.get("/api/system")).json())["checks"]
        assert {x["name"]: x.get("app") for x in checks}["Sonarr folder"] == "sonarr"
        assert [x["ok"] for x in checks if x["name"] == "Sonarr"] == [False]
    ui.run(steps)


def test_latest_version_says_why(monkeypatch):
    def refuse(url, timeout):
        raise web.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    monkeypatch.setattr(web.urllib.request, "urlopen", refuse)
    assert "private" in web.latest_version()[1]


def test_choosing_a_password(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "SESSIONS", tmp_path / "s.json")
    answers = iter(["", "short", PASSWORD, "different", PASSWORD, PASSWORD, ""])
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: next(answers))
    names = iter(["", "two words", "Sam"])
    monkeypatch.setattr("builtins.input", lambda _: next(names))
    cfg = {}
    setup.ask_sign_in(cfg)
    assert check_password(PASSWORD, cfg["web_password"]) and cfg["web_username"] == "admin"
    before = cfg["web_password"]
    setup.ask_sign_in(cfg)                                             # a new name, and the same password
    assert cfg == {"web_password": before, "web_username": "Sam"} and auth.same_username(" sam", cfg)


def test_username(ui):
    async def steps(c):
        async def enter(**b):
            r = await c.post("/api/login", json=b, headers=H)
            return r.status, (await r.json()).get("error")
        wrong = (403, "Wrong username or password.")
        assert await enter(username="sam", password=PASSWORD) == wrong and await enter(username="admin", password="x") == wrong
        assert (await enter(password=PASSWORD))[0] == 400
        assert (await enter(username="admin", password=PASSWORD))[0] == 200      # from before there were usernames
        ui.cfg["web_username"] = "Zoe"
        assert await enter(username="admin", password=PASSWORD) == wrong
        assert (await enter(username="zoe", password=PASSWORD))[0] == 200
    ui.run(steps, sign_in=False)


def test_off_without_a_password(ui):
    assert asyncio.run(web.start_web(ui.d, {"channel": "Films"}, NSLog())) is None


def test_a_whole_season_at_once(ui):
    for n in (1, 2):
        forward(ui, ui.d, 10 + n, f"Other Thing S01E0{n}.mkv")

    async def steps(c):
        add = {"ids": [12, 11], "app": "sonarr", "key": 88, "folder": "/media/One", "profile": 4}
        assert await post(c, "add", **add) == (200, {"label": "Other Thing", "count": 2})
        await settle(ui.d)
    ui.run(steps)
    assert len(ui.sonarr.added) == 1 and [f["episodeIds"] for i in ui.imports for f in i["files"]] == [[91], [92]] and ui.d.view()["attention"] == []
    assert ui.d.state.d["names"] == {}                               # its own name needs no remembering


def test_names_watching_and_queue(ui):
    forward(ui, ui.d, 11, "Reality Shw S01E05.mkv")

    async def steps(c):
        assert (await post(c, "watch", ids=[11], app="sonarr", q="Reality Shw", on=True)) == (200, {"found": False})
        assert (await (await c.get("/api/state")).json())["attention"][0]["watch"]["q"] == "Reality Shw"
        assert (await post(c, "watch", ids=[11], on=False))[0] == 200
        for wrong in ({"ids": []}, {"ids": 11}, {"ids": [99]}):
            assert (await post(c, "dismiss", **wrong))[0] == 400
        assert (await post(c, "show", ids=[11], app="radarr", show=5))[0] == 400
        assert (await post(c, "pause", on=True))[0] == 200
        assert (await post(c, "show", ids=[11], app="sonarr", show=5)) == (200, {"label": "Real Show", "count": 1})
        assert (await post(c, "top", id=11))[0] == 200 and (await post(c, "top", id=5))[0] == 400
        assert (await (await c.get("/api/state")).json())["held"] == "paused"
        names = await (await c.get("/api/names")).json()
        assert names == [{"key": "realityshw", "name": "Reality Shw", "title": "Real Show", "app": "Sonarr"}]
        await post(c, "pause", on=False)
        await settle(ui.d)
        assert (await post(c, "names/forget", key="realityshw"))[0] == 200
        assert (await post(c, "names/forget", key="realityshw"))[0] == 400
        hours = {"on": True, "from": "23:00", "to": "07:00"}
        for wrong in ({**hours, "from": "25:00"}, {**hours, "to": ""}, {**hours, "to": "23:00"}):
            assert (await post(c, "settings", min_free_gb=5, hours=wrong))[0] == 400
        assert (await post(c, "settings", min_free_gb=5, hours=hours))[0] == 200 and ui.d.hours == hours
        assert (await (await c.get("/api/settings")).json())["hours"] == hours
    ui.run(steps)
    assert len(ui.imports) == 1


def test_a_show_that_waits_for_approval(ui):
    """TheTVDB lists new entries by name before their details can be loaded."""
    ui.sonarr.drafts.append("88")
    forward(ui, ui.d, 11, "Other Thing S01E01.mkv")

    async def steps(c):
        assert len(await (await c.get("/api/lookup?app=sonarr&q=other")).json()) == 1
        ui.d.state.d["attention"]["11"]["found"] = {"title": "Other Thing"}
        add = {"id": 11, "app": "sonarr", "key": 88, "folder": "/media/One", "profile": 4}
        status, out = await post(c, "add", **add)
        assert status == 400 and "waiting for approval" in out["error"] and ui.sonarr.added == []
        assert ui.d.view()["attention"][0]["found"] is None
        watch = {"ids": [11], "app": "sonarr", "q": "Other Thing", "on": True}
        assert (await post(c, "watch", **watch))[1] == {"found": False}
        ui.sonarr.drafts.clear()                                     # approved
        ui.d.state.d["attention"]["11"]["watch"]["next"] = 0
        await ui.d.look_for_titles()
        assert ui.d.view()["attention"][0]["found"]["title"] == "Other Thing"
        assert (await post(c, "add", **add))[0] == 200
    ui.run(steps)


def test_tags_when_adding(ui):
    forward(ui, ui.d, 11, "Nope (2021).mkv")
    forward(ui, ui.d, 12, "Other Thing S01E01.mkv")

    async def steps(c):
        assert (await (await c.get("/api/choices?app=radarr")).json())["tags"] == ["4k_hdr", "kids"]
        add = {"id": 11, "app": "radarr", "key": 77, "folder": "/media/Two", "profile": 4}
        for wrong in (["fine", "not ok"], ["\u0d2e"], [""], "kids", [1]):
            assert (await post(c, "add", **add, tags=wrong))[0] == 400
        assert len(ui.radarr.tags) == 2 and ui.radarr.added == []        # nothing half done
        assert (await post(c, "add", **add, tags=["Kids", "4k_hdr", "malayalam", "malayalam"]))[0] == 200
        assert (await post(c, "add", **{**add, "id": 12, "app": "sonarr", "key": 88}))[0] == 200
    ui.run(steps)
    assert ui.radarr.added[0]["tags"] == [1, 2, 3] and ui.radarr.tags[2]["label"] == "malayalam"
    assert ui.sonarr.added[0]["tags"] == [] and len(ui.sonarr.tags) == 2


JPEG = b"\xff\xd8\xff" + b"x" * 50


def test_posters_from_the_library(ui):
    ui.radarr.posters["1/poster-250.jpg"] = JPEG
    ui.radarr.posters["2/poster-250.jpg"] = b"<script>alert(1)</script>"
    forward(ui, ui.d, 11, "Known 2024.mkv")
    forward(ui, ui.d, 12, "Has File (2020).mkv")
    forward(ui, ui.d, 13, "Nope (2021).mkv")

    async def steps(c):
        s = await (await c.get("/api/state")).json()
        assert (s["history"][0]["app_id"], s["history"][0]["title_id"]) == ("radarr", 1)
        assert {a["id"]: a["poster"] for a in s["attention"]} == {12: {"app": "radarr", "id": 3}, 13: None}
        for _ in range(2):
            r = await c.get("/api/poster?app=radarr&id=1")
            assert r.status == 200 and await r.read() == JPEG and r.content_type == "image/jpeg"
            assert "max-age" in r.headers["Cache-Control"] and r.headers["X-Content-Type-Options"] == "nosniff"
        assert ui.pictures == 1                                       # the second one came from memory
        for wrong, status in (("app=radarr&id=2", 404), ("app=radarr&id=9", 404), ("app=radarr&id=../../x", 400),
                              ("app=gone&id=1", 400), ("app=radarr", 400), ("app=radarr&new=77", 404)):
            assert (await c.get("/api/poster?" + wrong)).status == status, wrong
        c.session.cookie_jar.clear()
        assert (await c.get("/api/poster?app=radarr&id=1")).status == 401
    ui.run(steps)


def test_posters_of_new_titles(ui, monkeypatch):
    good = "https://image.tmdb.org/t/p/original/a.jpg"
    asked = []

    def images(url):
        return [{"coverType": "fanart", "remoteUrl": good}, {"coverType": "poster", "remoteUrl": url}]
    ui.radarr.web[0]["images"] = images(good)
    ui.radarr.web += [{"tmdbId": 100 + i, "title": "Nope", "year": 1950 + i, "images": images(u)} for i, u in enumerate((
        "http://image.tmdb.org/a.jpg", "https://127.0.0.1/a.jpg", "https://image.tmdb.org.evil.example/a.jpg",
        "https://image.tmdb.org@evil.example/a.jpg", "file:///etc/passwd", "", None))]

    async def steps(c):
        def answer(req, timeout):
            asked.append(req.full_url)
            import io
            return io.BytesIO(JPEG)
        c.server.app[web.UI_KEY].posters.web.open = answer
        found = await (await c.get("/api/lookup?app=radarr&q=nope")).json()
        assert [x["poster"] for x in found] == [True] + [False] * 7 and "tmdb.org" not in json.dumps(found)
        assert (await c.get("/api/poster?app=radarr&new=77")).status == 200
        assert (await c.get("/api/poster?app=radarr&new=101")).status == 404
    ui.run(steps)
    assert asked == ["https://image.tmdb.org/t/p/w185/a.jpg"]


def test_memory_for_posters_is_limited(monkeypatch):
    from types import SimpleNamespace
    from telegarr import posters
    monkeypatch.setattr(posters, "KEEP", 200)
    p = posters.Posters()
    app = SimpleNamespace(url="x", picture=lambda path, most: JPEG)
    for i in range(10):
        assert p.get(app, i) == JPEG
    assert len(p.held) == 3 and p.size == sum(map(len, p.held.values())) <= 200


def test_older_imports_get_their_poster(ui):
    old = {"how": "Exact name", "file": "x", "at": 1}
    ui.d.state.d["history"] = [{"title": "Known (2024)", "app": "Radarr", "kind": "radarr", **old},
                               {"title": "Real Show S01E05", "app": "Sonarr", "kind": "sonarr", **old},
                               {"title": "Gone (1990)", "app": "Radarr", "kind": "radarr", **old}]
    ui.d.fill_history()
    assert [x.get("title_id") for x in ui.d.state.d["history"]] == [1, 5, None]


def test_themes_name_the_same_colors():
    css = (web.STATIC / "app.css").read_text()
    reactor, wellspring = (set(re.findall(r"(--[\w-]+):", css.split(start)[1].split("}")[0]))
                          for start in (":root{color-scheme:dark;", ":root[data-theme=wellspring]{"))
    assert reactor - wellspring == {"--ink", "--amber-ink"} and wellspring <= reactor      # the text on bright buttons
    assert set(re.findall(r"var\((--[\w-]+)\)", css)) <= reactor | {"--mono", "--glow"}
