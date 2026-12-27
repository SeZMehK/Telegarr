"""Events and log files."""
import logging
import os
from datetime import datetime, timedelta

import pytest
from webui import H

from telegarr import logs as logs_module
from telegarr.logs import LINE, TRACE, Logs

log = logging.getLogger("telegarr")
KEY = "0123456789abcdef-key"


@pytest.fixture
def start(tmp_path):
    made = []
    level = log.level

    def go(**cfg):
        for old in made:
            old.stop()
        made.append(Logs({"apps": [{"key": KEY}], **cfg}, tmp_path / "logs"))
        made[-1].start()
        return made[-1]
    yield go
    for old in made:
        old.stop()
    log.setLevel(level)


def text(logs, name="telegarr.txt"):
    path = logs.folder / name
    return path.read_text() if path.exists() else ""


def test_the_same_line_as_the_other_apps(start):
    logs = start()
    log.warning("Needs attention: %s", "A (2024)")
    line = text(logs).splitlines()[-1]
    assert LINE.fullmatch(line) and line.split("|")[1] == "Warn" and line.endswith("|Needs attention: A (2024)")
    assert oct((logs.folder / "telegarr.txt").stat().st_mode)[-3:] == "600"


def test_levels(start):
    assert start().level == "debug"                                  # as in Sonarr, unless somebody chose another
    logs = start(log_level="info")
    log.info("one")
    log.debug("two")
    assert not text(logs, "telegarr.debug.txt") and "two" not in text(logs)
    logs.cfg["log_level"] = "debug"
    logs.set_level()
    log.debug("three")
    log.log(TRACE, "four")
    assert "three" in text(logs, "telegarr.debug.txt") and "three" not in text(logs)
    assert not text(logs, "telegarr.trace.txt")
    logs.cfg["log_level"] = "trace"
    logs.set_level()
    log.log(TRACE, "five")
    assert "five" in text(logs, "telegarr.trace.txt") and "five" not in text(logs, "telegarr.debug.txt")
    logs.cfg["log_level"] = "info"
    logs.set_level()
    log.debug("six")
    assert "six" not in text(logs, "telegarr.debug.txt") and len(logs.page()[0]) == 1      # events are Info and up


def test_nothing_secret_is_written(start):
    hook = "https://discord.com/api/webhooks/123/very-secret"
    logs = start(connect={"discord": {"url": hook}}, api_hash="hash-of-mine")
    try:
        raise OSError(f"no luck with {hook}")
    except OSError:
        log.exception("Key %s and hash-of-mine", KEY)
    logs.cfg["apps"].append({"key": "a-brand-new-key"})               # added while it runs
    log.info("a-brand-new-key")
    for shown in (text(logs), str(logs.page())):
        assert not any(x in shown for x in (KEY, "very-secret", "hash-of-mine", "brand-new"))
        assert "(removed)" in shown and "no luck with" in shown


def test_a_file_name_cannot_fake_an_entry(start):
    logs = start()
    log.info("Queued: %s", "a\n2026-01-01 00:00:00.0|Error|Web|fake")
    assert len(text(logs).splitlines()) == 1 and [e["level"] for e in logs.page()[0]] == ["Info"]


def test_events_come_back_after_a_restart(start, monkeypatch):
    monkeypatch.setattr(logs_module, "MB", 500)                    # so the files start over a few times
    logs = start()
    for i in range(30):
        log.info("event %d", i)
    try:
        raise ValueError("why")
    except ValueError:
        log.exception("broken")
    assert len(logs.listing()) > 2
    before = [(e["text"], e["more"]) for e in logs.page(size=99)[0]]
    logs = start()
    after = [(e["text"], e["more"]) for e in logs.page(size=99)[0]]
    assert after == before and before[0][0] == "broken" and "ValueError: why" in before[0][1]
    logs.clear()
    assert start().page()[0] == [] and text(logs)                    # cleared for good, the files stay


def test_older_files_are_numbered_before_txt(start, monkeypatch, tmp_path):
    (tmp_path / "logs").mkdir()
    for old, new in (("telegarr.txt.1", 0), ("telegarr.txt.3", 2), ("telegarr.debug.txt.1", 0)):
        (tmp_path / "logs" / old).write_text(f"{datetime.now():%Y-%m-%d} 00:00:00.0|Info|Web|{old}\n")
    logs = start()                                                   # up to 0.16 the number came last
    assert sorted(f["name"] for f in logs.listing()) == ["telegarr.0.txt", "telegarr.2.txt", "telegarr.debug.0.txt"]
    assert [e["text"] for e in logs.page()[0]] == ["telegarr.txt.1", "telegarr.txt.3"]
    monkeypatch.setattr(logs_module, "MB", 500)
    logs.set_level()
    for i in range(40):
        log.info("event %d", i)
    names = [f["name"] for f in logs.listing()]
    assert {"telegarr.txt", "telegarr.0.txt", "telegarr.1.txt"} <= set(names) and not list(logs.folder.glob("*.txt.*"))
    assert "event 0" not in text(logs, "telegarr.0.txt") and "event 39" in text(logs) + text(logs, "telegarr.0.txt")
    assert logs.read("telegarr.0.txt") and logs.read("telegarr.txt.1") is None


def test_size_limit(start):
    assert [h.maxBytes for h in start().files] == [1024**2] * 3
    logs = start(log_size=4)
    assert [h.maxBytes for h in logs.files] == [4 * 1024**2] * 3
    logs.cfg["log_size"] = 11
    logs.set_level()
    assert [h.maxBytes for h in logs.files] == [1024**2] * 3


def test_events_go_after_a_week(start, tmp_path):
    (tmp_path / "logs").mkdir()
    lines = [f"{datetime.now() - timedelta(days=d):%Y-%m-%d} 23:00:00.0|Info|Web|{d} days ago" for d in (9, 8, 7, 1)]
    (tmp_path / "logs/telegarr.txt").write_text("\n".join(lines) + "\n")
    logs = start()
    assert [e["text"] for e in logs.page()[0]] == ["1 days ago", "7 days ago"]
    logs.events.list[0]["at"] = "2020-01-01 00:00:00.0"              # it got older while Telegarr ran
    assert [e["text"] for e in logs.page()[0]] == ["1 days ago"] and "9 days ago" in text(logs)


def test_update_logs(start, tmp_path):
    logs = start()
    assert logs.listing(True) == []
    folder = tmp_path / "logs/update"
    folder.mkdir()
    (folder / "2026.12.27-14.34.05.txt").write_text(f"it said {KEY}")
    (folder / "notes.txt").write_text("not ours")
    os.symlink("/etc/hostname", folder / "2026.12.27-14.35.05.txt")
    log.info("one")
    assert [f["name"] for f in logs.listing(True)] == ["2026.12.27-14.34.05.txt"]
    assert logs.read("2026.12.27-14.34.05.txt", True) == b"it said (removed)"
    assert logs.read("2026.12.27-14.34.05.txt") is None and logs.read("telegarr.txt", True) is None
    assert logs.read("notes.txt", True) is None and logs.read("2026.12.27-14.35.05.txt", True) is None
    logs.delete(True)
    assert logs.listing(True) == [] and (folder / "notes.txt").exists() and "one" in text(logs)


def test_pages_and_filter(start):
    logs = start()
    for i in range(120):
        log.log(logging.ERROR if i % 40 == 0 else logging.INFO, "event %d", i)
    first, more = logs.page()
    second, _ = logs.page(before=first[-1]["id"])
    assert more and first[0]["text"] == "event 119" and second[0]["text"] == "event 69"
    assert [e["text"] for e in logs.page("Warn")[0]] == ["event 80", "event 40", "event 0"]


def test_without_a_folder_it_still_runs(tmp_path):
    (tmp_path / "file").write_text("")
    logs = Logs({}, tmp_path / "file" / "logs")
    logs.start()
    log.info("still here")
    logs.stop()
    assert logs.page()[0][0]["text"] == "still here" and logs.listing() == []


def test_web(ui):
    async def steps(c):
        ui.logs.start()
        try:
            log.warning("hello")
            r = await c.post("/api/general", json={"log_level": "debug"}, headers=H)
            assert r.status == 200 and (await (await c.get("/api/general")).json()) == {"log_level": "debug", "log_size": 1}
            for size, status in ((5, 200), (0, 400), (11, 400), ("5", 400), (True, 400), (2.5, 400)):
                r = await c.post("/api/general", json={"log_level": "debug", "log_size": size}, headers=H)
                assert r.status == status, size
            assert (await (await c.get("/api/general")).json())["log_size"] == 5
            assert (await c.post("/api/general", json={"log_level": "all"}, headers=H)).status == 400
            await c.get("/api/library?app=radarr&q=known")
            found = await (await c.get("/api/events?level=Warn")).json()
            assert found["events"][-1]["text"] == "hello" and found["more"] is False
            names = {f["name"] for f in (await (await c.get("/api/logs")).json())["files"]}
            assert names == {"telegarr.txt", "telegarr.debug.txt"}
            r = await c.get("/api/logs/telegarr.debug.txt")
            assert "attachment" in r.headers["Content-Disposition"] and r.content_type == "text/plain"
            assert "Radarr: [GET] /api/v3/movie: 200.OK (" in await r.text()
            (ui.logs.folder / "other.txt").write_text("no")
            (ui.logs.folder / "telegarr.9.txt").symlink_to(web_config(ui))
            for wrong in ("other.txt", "..%2Fconfig.json", ".cleared", "telegarr.9.txt"):
                assert (await c.get("/api/logs/" + wrong)).status == 404, wrong
            assert (await c.post("/api/logs/delete", json={}, headers=H)).status == 200
            left = (await (await c.get("/api/logs")).json())["files"]
            assert "hello" not in text(ui.logs) and "Log files deleted" in text(ui.logs) and len(left) <= 2
            assert (await c.post("/api/events/clear", json={}, headers=H)).status == 200
            assert (await (await c.get("/api/events")).json())["events"] == []
            (ui.logs.folder / "update").mkdir()
            (ui.logs.folder / "update/2026.12.27-14.34.05.txt").write_text("installed")
            found = await (await c.get("/api/logs?updates")).json()
            assert [f["name"] for f in found["files"]] == ["2026.12.27-14.34.05.txt"] and found["folder"].endswith("/logs/update")
            assert await (await c.get("/api/logs/2026.12.27-14.34.05.txt?updates")).text() == "installed"
            for wrong in ("telegarr.txt", "..%2Ftelegarr.txt"):
                assert (await c.get(f"/api/logs/{wrong}?updates")).status == 404, wrong
            assert (await c.post("/api/logs/delete", json={"updates": True}, headers=H)).status == 200
            assert not list((ui.logs.folder / "update").iterdir()) and text(ui.logs)
            c.session.cookie_jar.clear()
            for page in ("logs/telegarr.txt", "logs?updates", "logs/2026.12.27-14.34.05.txt?updates"):
                assert (await c.get("/api/" + page)).status == 401, page
        finally:
            ui.logs.stop()
            log.setLevel("INFO")
    ui.run(steps)


def web_config(ui):
    path = ui.root / "secret.json"
    path.write_text("{}")
    return path
