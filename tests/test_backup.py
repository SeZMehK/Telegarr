"""Presets, the Recycling Bin, and backups."""
import copy
import json

import pytest
from fakes import forward
from webui import PASSWORD, H

from telegarr import backup, service, web


async def post(c, path, **data):
    r = await c.post("/api/" + path, json=data, headers=H)
    return r.status, await r.json()


def test_presets(ui):
    forward(ui, ui.d, 11, "Nope (2021).mkv")
    good = {"app": "radarr", "name": "  Malayalam   movie ", "folder": "/media/Two", "profile": 4, "tags": ["kids"]}

    async def steps(c):
        status, made = await post(c, "presets", **good)
        assert status == 200 and made["name"] == "Malayalam movie"
        for wrong in ({"folder": "/etc"}, {"profile": 99}, {"name": " "}, {"app": "gone"}, {"tags": "x"}, {"tags": [""]}):
            assert (await post(c, "presets", **{**good, **wrong}))[0] == 400, wrong
        await post(c, "presets", **{**good, "name": "MALAYALAM MOVIE", "folder": "/media/One"})      # replaces it
        await post(c, "presets", **{**good, "app": "sonarr"})
        mine = (await (await c.get("/api/choices?app=radarr")).json())["presets"]
        assert [(p["name"], p["folder"]) for p in mine] == [("MALAYALAM MOVIE", "/media/One")]
        p = mine[0]
        assert (await post(c, "add", id=11, app="radarr", key=77, folder=p["folder"], profile=p["profile"],
                           monitor=p["monitor"], series_type=p["type"], tags=p["tags"]))[0] == 200
        assert len((await (await c.get("/api/settings")).json())["presets"]) == 2
        await post(c, "presets/delete", id=p["id"])
        assert [x["app"] for x in ui.cfg["presets"]] == ["sonarr"]
        ui.d.pending.clear()
        assert (await post(c, "apps/delete", id="sonarr"))[0] == 200 and ui.cfg["presets"] == []
    ui.run(steps)
    assert ui.radarr.added[0]["rootFolderPath"] == "/media/One" and ui.radarr.added[0]["tags"] == [1]


def test_recycling_bin(ui):
    async def steps(c):
        assert await (await c.get("/api/recycles?app=radarr")).json() == {"bin": False, "days": 7}
        ui.radarr.bin = "/media/bin"
        assert (await (await c.get("/api/recycles?app=radarr")).json())["bin"] is True
        checks = {x["name"]: x for x in (await (await c.get("/api/system")).json())["checks"]}
        assert checks["Radarr Recycling Bin"]["ok"] is True and "7 days" in checks["Radarr Recycling Bin"]["detail"]
        assert checks["Sonarr Recycling Bin"]["ok"] is None and "for good" in checks["Sonarr Recycling Bin"]["detail"]
    ui.run(steps)


def test_dismiss_in_the_web_ui(ui):
    forward(ui, ui.d, 11, "Known Reject 2024.mkv")

    async def steps(c):
        assert await post(c, "dismiss", ids=[11], delete=True) == (200, {"deleted": 1})
    ui.run(steps)
    assert not (ui.root / "movies/Known Reject 2024").exists()


SECRETS = ("api-hash-of-mine", "12345678")


def fill(ui):
    ui.cfg.update(api_id=12345678, api_hash=SECRETS[0], link="http://t:8990", log_level="debug",
                  hours={"on": True, "from": "23:00", "to": "07:00"},
                  connect={"discord": {"on": True, "url": "https://discord.com/api/webhooks/1/abc", "triggers": ["attention"],
                                       "username": "Telegarr", "avatar": ""},
                           "homeassistant": {"on": False, "url": "", "triggers": []}},
                  presets=[{"id": "ab", "name": "P", "app": "radarr", "folder": "/media/One", "profile": 4,
                            "monitor": "none", "type": "standard", "tags": ["kids"]}])
    ui.d.state.d["names"]["realityshw"] = {"name": "Reality Shw", "app": "sonarr", "show": 5, "title": "Real Show", "at": 1}
    forward(ui, ui.d, 11, "Known 2024.mkv")


def test_history_keeps_what_downloading_again_needs():
    x = {"title": "A", "app": "Radarr", "kind": "radarr", "how": "Cancelled", "file": "a.mkv", "at": 1}
    more = {"result": "cancelled", "msg": 5, "channel": -100}
    assert backup.read_import({**x, **more}) == {**x, **more}
    assert backup.read_import({**x, "result": "<b>", "msg": "5", "channel": -100}) == x


def test_backup_and_restore(ui):
    fill(ui)
    before = copy.deepcopy({k: v for k, v in ui.cfg.items()})

    async def steps(c):
        assert (await post(c, "backup", password="wrong"))[0] == 403
        status, data = await post(c, "backup", password=PASSWORD)
        assert status == 200
        dump = json.dumps(data)
        assert "secret-key" in dump and not any(s in dump for s in (*SECRETS, ui.cfg["web_password"], "web_password", "api_id"))

        # Somebody changes everything
        ui.d.state.d.update(names={}, history=[{"title": "New", "app": "Radarr", "kind": "radarr", "how": "x", "file": "f", "at": 9e9}])
        ui.d.state.d["totals"] = {"radarr": 1, "sonarr": 0, "bytes": 1, "since": None}
        for k in ("apps", "connect", "presets", "link", "hours", "radarr_url"):
            ui.cfg.pop(k, None)
        ui.cfg["min_free_gb"] = 99
        assert await post(c, "restore", **data) == (200, {"problems": []})
        for k in ("min_free_gb", "hours", "link", "connect", "presets", "log_level", "api_hash", "api_id", "web_password", "radarr_url"):
            assert ui.cfg[k] == before[k], k
        saved = json.loads(web.CONFIG.read_text())
        assert saved == ui.cfg and [a.id for a in ui.d.apps] == ["radarr", "sonarr"]
        s = json.loads(service.STATE.read_text())
        assert "realityshw" in s["names"] and [h["title"] for h in s["history"]] == ["New", "Known (2024)"]
        await post(c, "restore", **data)                                       # twice changes nothing
        assert len(ui.d.state.d["history"]) == 2
        data["settings"]["apps"][0]["local_dir"] = "/nowhere/at/all"
        status, out = await post(c, "restore", **data)
        assert status == 200 and "Is the storage mounted" in out["problems"][0]
        ui.d.pending.append(service.Job(1, "x", ".mkv", 1))
        assert (await post(c, "restore", **data))[0] == 400                    # not while videos wait
        ui.d.pending.clear()
    ui.run(steps)


def test_damaged_backups_change_nothing(ui):
    fill(ui)
    good = json.loads(json.dumps(backup.make(ui.cfg, ui.d.state.d)))

    def broken(*path, value):
        data = copy.deepcopy(good)
        at = data
        for k in path[:-1]:
            at = at[k]
        at[path[-1]] = value
        return data
    s = "settings"
    bad = [{}, {"telegarr": "1"}, broken(s, value=[]), broken(s, "apps", value=None), broken(s, "apps", 0, "kind", value="lidarr"),
           broken(s, "apps", 0, "url", value="file:///etc/passwd"), broken(s, "apps", 0, "id", value="../x"),
           broken(s, "apps", 0, "local_dir", value="relative"), broken(s, "apps", 1, "name", value="RADARR"),
           broken(s, "apps", 0, "key", value=5), broken(s, "min_free_gb", value="many"), broken(s, "min_free_gb", value=-1),
           broken(s, "hours", "from", value="25:00"), broken(s, "link", value="javascript:alert(1)"),
           broken(s, "presets", 0, "app", value="gone"), broken(s, "presets", 0, "tags", value="x"),
           broken(s, "connect", "discord", "url", value="https://evil.example/api/webhooks/1/a"),
           broken(s, "connect", "discord", "username", value="discord"), broken("names", value=[1]),
           broken("names", "realityshw", "show", value="5"), broken("history", value={"a": 1}), broken("history", 0, "kind", value="x"),
           broken("history", 0, "at", value="now"), broken("totals", "radarr", value=-4)]
    before = copy.deepcopy(ui.cfg), copy.deepcopy(ui.d.state.d)

    async def steps(c):
        for data in bad:
            r = await c.post("/api/restore", json=data, headers=H)
            assert r.status == 400 and "backup" in (await r.json())["error"], data
        assert (ui.cfg, ui.d.state.d) == before
        extra = broken(s, "web_password", value="mine now")                    # what doesn't belong is left out
        extra[s]["api_hash"] = extra[s]["channel"] = "x"
        extra[s]["connect"]["discord"]["icon"] = "https://evil.example/a.png"
        assert (await post(c, "restore", **extra))[0] == 200
        assert ui.cfg["web_password"] == before[0]["web_password"] and ui.cfg["channel"] == "Films"
        assert "icon" not in ui.cfg["connect"]["discord"]
    ui.run(steps)


def test_a_long_history_fits(ui):
    fill(ui)
    ui.d.state.d["history"] = [{**ui.d.state.d["history"][0], "title": "T" * 200, "file": "f" * 200, "at": i} for i in range(5000)]
    ui.d.state.d["keep"] = 5000

    async def steps(c):
        _, data = await post(c, "backup", password=PASSWORD)
        assert len(json.dumps(data)) > 2_000_000 and data["keep"] == 5000
        ui.d.keep(100)
        assert (await post(c, "restore", **data))[0] == 200
        assert ui.d.state.d["keep"] == 5000 and len(ui.d.state.d["history"]) == 5000
        assert (await post(c, "restore", **{**data, "keep": 5001}))[0] == 400
        del data["keep"]                                               # from before 0.15.0: stays as it was
        assert (await post(c, "restore", **data))[0] == 200 and ui.d.state.d["keep"] == 5000
    ui.run(steps)


@pytest.mark.parametrize("more", [True, False])
def test_totals_after_a_restore(more):
    state = {"names": {}, "history": [], "keep": 500, "totals": {"radarr": 5, "sonarr": 0, "bytes": 5, "since": None}}
    theirs = {"radarr": 9 if more else 1, "sonarr": 0, "bytes": 1, "since": 3}
    backup.merge(state, {"names": {}, "history": [], "totals": theirs})
    assert state["totals"]["radarr"] == (9 if more else 5)
