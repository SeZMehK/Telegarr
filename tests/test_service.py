"""The whole path from a forwarded message to an import, with a fake Telegram and Radarr/Sonarr."""
import asyncio
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import pytest

from telegarr import service, setup
from telegarr.arr import Arr

real_sleep = asyncio.sleep


class FakeArr(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        w = self.server.world
        if w.errors:
            w.errors -= 1
            return self.reply({}, 503)
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        what = url.path.split("/api/v3/")[1]
        if what == "system/status":
            return self.reply({"appName": "Radarr", "version": "6"})
        if what == "filesystem":
            return self.reply({"directories": [{"name": "movies"}]})
        if what == "movie":
            return self.reply(w.movies)
        if what == "series":
            return self.reply(w.series)
        if what.startswith("command"):
            return self.reply({"id": 1, "status": "completed"})
        assert query["folder"].startswith("/app/"), "the app must get its own path"
        items = []
        for f in w.local(query["folder"]).iterdir():
            name = f.stem
            i = {"path": f"{query['folder']}/{f.name}", "folderName": name, "quality": {},
                 "languages": [{"id": 0}], "rejections": []}
            if "Known" in name:
                i["movie"] = w.movies[0]
            if "Reject" in name:
                i["rejections"] = [{"reason": "Not an upgrade"}]
            if "Real.Show" in name or query.get("seriesId"):
                i["series"] = w.series[0]
                i["episodes"] = [{"id": 7, "seasonNumber": 1, "episodeNumber": 5, "hasFile": "E09" in name}]
            items.append(i)
        self.reply(items)

    def do_POST(self):
        w = self.server.world
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        w.imports.append(body)
        for f in body["files"]:
            if "Stuck" not in f["path"]:
                os.remove(w.local(f["path"]))
        self.reply({"id": 1, "status": "queued"})


class FakeTelegram:
    def __init__(self):
        self.messages, self.status, self.next_id = [], {}, 900
        self.downloads = self.broken = 0

    async def get_messages(self, channel, ids=None, limit=0, min_id=0):
        if ids:
            return next((m for m in self.messages if m.id == ids), None)
        return [m for m in reversed(self.messages) if m.id > min_id]

    async def send_message(self, channel, text, reply_to, parse_mode):
        self.next_id += 1
        self.status[self.next_id] = [reply_to, text]
        return NS(id=self.next_id)

    async def edit_message(self, channel, sid, text, parse_mode):
        self.status[sid].append(text)

    async def download_media(self, msg, file, progress_callback):
        self.downloads += 1
        if self.broken:
            self.broken -= 1
            file.write(b"1")
        else:
            file.write(b"12345")

    def last(self, mid):
        return next(v[-1] for v in self.status.values() if v[0] == mid)


@pytest.fixture
def world(tmp_path, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeArr)
    w = NS(imports=[], errors=0, tg=FakeTelegram(), root=tmp_path,
           local=lambda p: tmp_path / p.removeprefix("/app/"),
           movies=[{"id": 1, "title": "Known", "year": 2024},
                   {"id": 2, "title": "Adventures", "year": 2026, "originalLanguage": {"id": 9}},
                   {"id": 3, "title": "Has File", "year": 2020, "hasFile": True}],
           series=[{"id": 5, "title": "Real Show"}])
    server.world = w
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(service, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(service.asyncio, "sleep", lambda s: real_sleep(0.01))
    url = f"http://127.0.0.1:{server.server_port}"
    for d in ("movies", "tv"):
        assert setup.prepare_folder(str(tmp_path / d)) is None

    def drop(sonarr=True):
        d = service.Drop(w.tg, 1, Arr("Radarr", url, "k", tmp_path / "movies", "/app/movies"),
                         Arr("Sonarr", url, "k", tmp_path / "tv", "/app/tv") if sonarr else None, 0)
        if d.state.d["baseline"] is None:
            d.state.d["baseline"] = 10
        return d
    w.drop, w.url = drop, url
    yield w
    server.shutdown()


def forward(w, drop, mid, name, size=5):
    w.tg.messages.append(NS(id=mid, message="", document=1, media=1,
                            file=NS(name=name, mime_type="video/x-matroska", ext=".mkv", size=size)))

    async def go():
        await drop.catch_up()
        worker = asyncio.ensure_future(drop.worker())
        for _ in range(2000):
            if not drop.queued:
                break
            await real_sleep(0.01)
        worker.cancel()
        assert not drop.queued
    asyncio.run(go())


@pytest.mark.parametrize("name,want", [
    ("[AB] Known (2024) 1080p.mkv", "Imported: Known (2024)"),
    ("@Ch - Advventures (2026) HD.mkv", "Imported: Adventures (2026) (close spelling"),
    ("Has Fille (2020).mkv", "already has a file"),
    ("Nope (2021).mkv", "isn't in Radarr"),
    ("NoYear.mkv", "no year"),
    ("Known Reject 2024.mkv", "won't import it: Not an upgrade"),
    ("Known Stuck 2024.mkv", "didn't move"),
    ("Real.Show.S01E05.mkv", "Imported: Real Show S01E05"),
    ("Reel Show S01E06.mkv", "Imported: Real Show S01E05 (close spelling"),
    ("Reel Show S01E09.mkv", "already has a file"),
    ("Other Thing S01E01.mkv", "isn't in Sonarr")])
def test_import(world, name, want):
    forward(world, world.drop(), 11, name)
    assert want in world.tg.last(11)


def test_forward_again_does_not_download_twice(world):
    d = world.drop()
    forward(world, d, 11, "Nope (2021).mkv")
    world.movies.append({"id": 4, "title": "Nope", "year": 2021})
    world.errors = 2                                  # and Radarr is briefly unavailable
    forward(world, d, 12, "Nope (2021).mkv")
    assert world.tg.last(12).startswith("Imported: Nope (2021)")
    assert world.tg.downloads == 1


def test_different_file_with_same_name_is_not_overwritten(world):
    d = world.drop()
    forward(world, d, 11, "Nope (2021).mkv")
    forward(world, d, 12, "Nope (2021).mkv", size=9)
    assert "different file" in world.tg.last(12)
    assert (world.root / "movies/Nope (2021)/Nope (2021).mkv").read_bytes() == b"12345"


def test_retry_and_give_up(world):
    d = world.drop()
    world.tg.broken = 1
    forward(world, d, 11, "Known 2024.mkv")
    assert world.tg.last(11).startswith("Imported")
    world.tg.broken = 9
    forward(world, d, 12, "Known 2024 b.mkv")
    assert "failed after 3 tries" in world.tg.last(12)
    assert not list((world.root / "movies/.incoming").iterdir())


def test_restart_and_old_messages(world):
    forward(world, world.drop(), 11, "Known 2024.mkv")
    d = world.drop()
    forward(world, d, 5, "Known old 2024.mkv")        # older than the first start
    assert world.tg.downloads == 1


def test_waits_for_storage(world):
    real, away = world.root / "movies", world.root / "away"
    real.rename(away)
    real.mkdir()                                      # an unmounted share: folder there, but empty

    def waiting():
        return any("Waiting for the storage" in str(v) for v in list(world.tg.status.values()))

    def back():                                       # only once Telegarr has said it is waiting
        deadline = time.monotonic() + 10
        while not waiting() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not list(real.iterdir())               # nothing was written to the local disk
        real.rmdir()
        away.rename(real)
    t = threading.Thread(target=back)
    t.start()
    forward(world, world.drop(), 11, "Known 2024.mkv")
    texts = next(v for v in world.tg.status.values() if v[0] == 11)
    assert any("Waiting for the storage" in str(x) for x in texts)
    assert texts[-1].startswith("Imported")


def test_app_not_set_up(world):
    forward(world, world.drop(sonarr=False), 11, "Real.Show.S01E05.mkv")
    assert "Sonarr isn't set up" in world.tg.last(11)
    assert world.tg.downloads == 0


def test_tidy_only_removes_empty_folders(world):
    base = Path(world.root / "movies")
    for n in ("empty", "full"):
        (base / n).mkdir()
    (base / "full/keep.mkv").write_text("x")
    for n in ("empty", "full", ".incoming"):
        os.utime(base / n, (0, 0))
    service.tidy([str(base)])
    assert sorted(p.name for p in base.iterdir()) == [".incoming", ".telegarr-storage", "full"]


def test_setup_refuses_unmounted_parent(tmp_path):
    assert "mounted" in setup.prepare_folder(str(tmp_path / "missing/folder"))


def test_setup_questions(world, monkeypatch, capsys):
    answers = iter(["y", world.url, str(world.root / "nope/x"), str(world.root / "movies"), "/app/movies"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: "secret")
    cfg = {}
    setup.ask_app(cfg, "Radarr", "movies")
    assert cfg == {"radarr_url": world.url, "radarr_key": "secret",
                   "radarr_local_dir": str(world.root / "movies"), "radarr_app_dir": "/app/movies"}
    out = capsys.readouterr().out
    assert "Radarr sees it too" in out and "Is the storage mounted?" in out and "secret" not in out
