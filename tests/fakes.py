"""A fake Telegram, Radarr and Sonarr for the tests."""
import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import pytest

from telegarr import service, storage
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
        if what == "episode":
            return self.reply(w.episodes)
        kind, _, num = what.partition("/")
        if kind in ("movie", "series", "episode"):
            things = {"movie": w.movies, "series": w.series, "episode": w.episodes}[kind]
            return self.reply(next(x for x in things if x["id"] == int(num)))
        if what.startswith("command"):
            return self.reply({"id": 1, "status": "completed"})
        if "movieId" in query or "seriesId" in query:
            # Like the real apps: with one of these, the folder is ignored and the library is listed
            return self.reply([{"path": f"/library/{i}.mkv", "folderName": "library", "quality": {}, "languages": [],
                                "rejections": [], "movie": w.movies[0], "series": w.series[0],
                                "episodes": [w.episodes[1]]} for i in range(3)])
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
            if "Real.Show" in name:
                i["series"] = w.series[0]
                i["episodes"] = [w.episodes[1 if "E09" in name else 0]]
            items.append(i)
        self.reply(items)

    def do_POST(self):
        w = self.server.world
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/manualimport"):       # which episode is this, given the show?
            for i in body:
                assert i["seriesId"] == 5 and isinstance(i["languages"], list)
                i["episodes"] = [] if "E99" in i["path"] else [w.episodes[1 if "E09" in i["path"] else 0]]
            return self.reply(body)
        w.imports.append(body)
        for f in body["files"]:
            assert f["path"].startswith("/app/"), "a library file must never be imported"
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
           series=[{"id": 5, "title": "Real Show"}],
           episodes=[{"id": 7, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 5, "hasFile": False},
                     {"id": 9, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 9, "hasFile": True}])
    server.world = w
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(service, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(service.asyncio, "sleep", lambda s: real_sleep(0.01))
    url = f"http://127.0.0.1:{server.server_port}"
    for d in ("movies", "tv"):
        assert storage.prepare_folder(str(tmp_path / d)) is None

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
