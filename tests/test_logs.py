"""Events and log files."""
import logging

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
    logs = start()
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
    monkeypatch.setattr(logs_module, "SIZE", 500)                    # so the files start over a few times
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
            assert r.status == 200 and (await (await c.get("/api/general")).json()) == {"log_level": "debug"}
            assert (await c.post("/api/general", json={"log_level": "all"}, headers=H)).status == 400
            await c.get("/api/library?app=radarr&q=known")
            found = await (await c.get("/api/events?level=Warn")).json()
            assert found["events"][-1]["text"] == "hello" and found["more"] is False
            names = {f["name"] for f in await (await c.get("/api/logs")).json()}
            assert names == {"telegarr.txt", "telegarr.debug.txt"}
            r = await c.get("/api/logs/telegarr.debug.txt")
            assert "attachment" in r.headers["Content-Disposition"] and r.content_type == "text/plain"
            assert "Radarr: [GET] /api/v3/movie: 200.OK (" in await r.text()
            (ui.logs.folder / "other.txt").write_text("no")
            (ui.logs.folder / "telegarr.txt.9").symlink_to(web_config(ui))
            for wrong in ("other.txt", "..%2Fconfig.json", ".cleared", "telegarr.txt.9"):
                assert (await c.get("/api/logs/" + wrong)).status == 404, wrong
            assert (await c.post("/api/logs/delete", json={}, headers=H)).status == 200
            left = await (await c.get("/api/logs")).json()
            assert "hello" not in text(ui.logs) and "Log files deleted" in text(ui.logs) and len(left) <= 2
            assert (await c.post("/api/events/clear", json={}, headers=H)).status == 200
            assert (await (await c.get("/api/events")).json())["events"] == []
            c.session.cookie_jar.clear()
            assert (await c.get("/api/logs/telegarr.txt")).status == 401
        finally:
            ui.logs.stop()
            log.setLevel("INFO")
    ui.run(steps)


def web_config(ui):
    path = ui.root / "secret.json"
    path.write_text("{}")
    return path
