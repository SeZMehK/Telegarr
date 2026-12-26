"""A fake Telegram, Radarr and Sonarr for the tests."""
import asyncio
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import pytest

from telegarr import arr, importing, service, storage
from telegarr.arr import Arr

real_sleep = asyncio.sleep


def squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def file_info(quality, size):
    return {"size": size, "quality": {"quality": {"name": quality}}}


class FakeArr(BaseHTTPRequestHandler):
    """Answers like the real apps do, as far as Telegarr uses them. server.me is one Radarr or Sonarr."""

    def log_message(self, *a):
        pass

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def parse(self, name):
        """The app's own reading of a name: only exact titles match."""
        me, out = self.server.me, {"title": name}
        quality = re.search(r"\d{3,4}p", name)
        quality = {"quality": {"name": f"WEBDL-{quality[0]}" if quality else "Unknown"}}
        clean = re.sub(r"^\[[^\]]*\]\s*", "", name)
        if me.kind == "radarr":
            mt = re.match(r"(.+?)[ ._(]+((?:19|20)\d\d)", clean)
            if mt:
                out["parsedMovieInfo"] = {"quality": quality}
                out["movie"] = next((m for m in me.movies if (squash(m["title"]), m["year"]) == (squash(mt[1]), int(mt[2]))), None)
            return out
        mt = re.match(r"(.+?)[ ._]+S(\d\d)E(\d\d)", clean) or re.match(r"(.+?) - ()(\d\d)\b", clean)
        if mt:
            number = int(mt[3])
            info = out["parsedEpisodeInfo"] = {"quality": quality, "seasonNumber": int(mt[2] or 0),
                                               "episodeNumbers": [number] if mt[2] else [],
                                               "absoluteEpisodeNumbers": [] if mt[2] else [number]}
            s = out["series"] = next((s for s in me.series if squash(mt[1]) in [squash(s["title"]), *map(squash, s.get("aliases", []))]), None)
            out["episodes"] = [e for e in me.episodes if s and e["seriesId"] == s["id"] and (
                (e["seasonNumber"], e["episodeNumber"]) == (info["seasonNumber"], number) if mt[2]
                else e.get("absoluteEpisodeNumber") == number)]
        return out

    def do_GET(self):
        w, me = self.server.world, self.server.me
        if w.errors:
            w.errors -= 1
            return self.reply({}, 503)
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        what = url.path.split("/api/v3/")[1]
        kind, _, num = what.partition("/")
        mine = ("movie", "moviefile") if me.kind == "radarr" else ("series", "episode", "episodefile")
        if kind in ("movie", "series", "episode", "episodefile") and kind not in mine:
            return self.reply({}, 404)
        if kind == "mediacover":
            assert self.headers["X-Api-Key"]
            w.pictures += 1
            data = me.posters.get(num)
            self.send_response(200 if data else 404)
            self.send_header("Content-Length", str(len(data or b"")))
            self.end_headers()
            return self.wfile.write(data or b"")
        if what == "system/status":
            return self.reply({"appName": me.kind.capitalize(), "version": "6"})
        if what == "filesystem":
            return self.reply({"directories": [{"name": n} for n in ("movies", "tv", "extra")]})
        if what == "parse":
            return self.reply(self.parse(query["title"]))
        if what == "rootfolder":
            return self.reply([{"path": "/media/One", "freeSpace": 5 * 2**40}, {"path": "/media/Two", "freeSpace": 2**40}])
        if what == "qualityprofile":
            return self.reply([{"id": 4, "name": "HD"}, {"id": 6, "name": "Any"}])
        if what == "config/mediamanagement":
            return self.reply({"recycleBin": me.bin, "recycleBinCleanupDays": 7})
        if what == "tag":
            return self.reply(me.tags)
        if what == "movie":
            return self.reply(me.movies)
        if what == "series":
            return self.reply(me.series)
        if what == "episode":
            return self.reply([e for e in me.episodes if e["seriesId"] == int(query["seriesId"])])
        if what in ("movie/lookup", "series/lookup"):
            term = query["term"].removeprefix("tvdb:")
            if term != query["term"] and term in me.drafts:
                return self.reply([])                 # found by name, but not approved yet
            return self.reply([x for x in me.web if squash(term) in squash(x["title"]) or term == str(x.get("tvdbId"))])
        if what == "movie/lookup/tmdb":
            return self.reply(next(x for x in me.web if x["tmdbId"] == int(query["tmdbId"])))
        if kind in ("movie", "series", "episode"):
            found = next((x for x in {"movie": me.movies, "series": me.series, "episode": me.episodes}[kind] if x["id"] == int(num)), None)
            return self.reply(found or {}, 200 if found else 404)
        if kind == "episodefile":
            return self.reply(file_info("HDTV-720p", 700 * 2**20))
        if kind == "command":
            return self.reply({"id": 1, "status": "completed"})
        assert what == "manualimport", what
        if "movieId" in query or "seriesId" in query:
            # Like the real apps: with one of these, the folder is ignored and the library is listed
            return self.reply([{"path": f"/library/{i}.mkv", "folderName": "library", "quality": {}, "languages": [],
                                "rejections": []} for i in range(3)])
        assert query["folder"].startswith(me.app_dir + "/"), "the app must get its own path"
        items = []
        for f in w.local(query["folder"]).iterdir():
            p = self.parse(f.stem)
            i = {"path": f"{query['folder']}/{f.name}", "folderName": f.stem, "quality": {},
                 "languages": [{"id": 0}], "rejections": []}
            i.update({k: p[k] for k in ("movie", "series", "episodes") if p.get(k)})
            if "Reject" in f.stem:
                i["rejections"] = [{"reason": "Not an upgrade"}]
            items.append(i)
        self.reply(items)

    def do_POST(self):
        w, me = self.server.world, self.server.me
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        what = self.path.split("/api/v3/")[1]
        if what == "tag":
            assert re.fullmatch("[a-z0-9-]+", body["label"])
            me.tags.append({"id": 1 + len(me.tags), "label": body["label"]})
            return self.reply(me.tags[-1], 201)
        if what in ("movie", "series"):
            me.added.append(body)
            assert body["rootFolderPath"] and body["qualityProfileId"] and "path" not in body
            new = {**body, "id": 50 + len(me.added), "hasFile": False}
            (me.movies if what == "movie" else me.series).append(new)
            if what == "series":
                me.episodes += [{"id": 90 + n, "seriesId": new["id"], "seasonNumber": 1, "episodeNumber": n, "hasFile": False}
                                for n in (1, 2)]
            return self.reply(new, 201)
        assert what == "command", what
        w.imports.append(body)
        for f in body["files"]:
            assert f["path"].startswith(me.app_dir + "/"), "a library file must never be imported"
            if "Stuck" not in f["path"]:
                os.remove(w.local(f["path"]))
        if w.lose_answer:
            w.lose_answer = False
            return self.reply({}, 502)
        self.reply({"id": 1, "status": "queued"})


class FakeTelegram:
    def __init__(self):
        self.messages, self.status, self.next_id = [], {}, 900
        self.downloads = self.broken = 0

    async def get_messages(self, channel, ids=None, limit=0, min_id=0):
        if isinstance(ids, list):
            return [next((m for m in self.messages if m.id == i), None) for i in ids]
        if ids:
            return next((m for m in self.messages if m.id == ids), None)
        return [m for m in reversed(self.messages) if m.id > min_id]

    async def iter_messages(self, channel, limit=None):
        for m in list(reversed(self.messages))[:limit]:
            yield m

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
    w = NS(imports=[], errors=0, pictures=0, lose_answer=False, tg=FakeTelegram(), root=tmp_path, servers=[],
           local=lambda p: tmp_path / p.removeprefix("/app/"))

    def start(kind, folder, **data):
        """One more Radarr or Sonarr. Returns (what it holds, the Arr for it)."""
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeArr)
        server.world = w
        server.me = me = NS(kind=kind, app_dir=f"/app/{folder}", movies=[], series=[], episodes=[], web=[], added=[], drafts=[], posters={}, bin="",
                         tags=[{"id": 1, "label": "kids"}, {"id": 2, "label": "4k_hdr"}])
        me.__dict__.update(data)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        w.servers.append(server)
        assert storage.prepare_folder(str(tmp_path / folder)) is None
        first = sum(s.me.kind == kind for s in w.servers) == 1
        me.url = f"http://127.0.0.1:{server.server_port}"
        me.arr = Arr(kind.capitalize() if first else f"{kind.capitalize()} {folder}", me.url, "k", tmp_path / folder,
                     me.app_dir, kind, kind if first else f"{kind}-{folder}")
        return me
    w.start = start
    w.radarr = start("radarr", "movies", movies=[
        {"id": 1, "title": "Known", "year": 2024},
        {"id": 2, "title": "Adventures", "year": 2026, "originalLanguage": {"id": 9}},
        {"id": 3, "title": "Has File", "year": 2020, "hasFile": True, "movieFile": file_info("WEBDL-720p", 1536 * 2**20)},
        {"id": 4, "title": "Known Reject", "year": 2024}, {"id": 5, "title": "Known Stuck", "year": 2024}],
        web=[{"tmdbId": 77, "title": "Nope", "year": 2021, "overview": "A film."}])
    w.sonarr = start("sonarr", "tv", series=[{"id": 5, "title": "Real Show", "year": 2020}], episodes=[
        {"id": 7, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 5, "hasFile": False},
        {"id": 9, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 9, "hasFile": True, "episodeFileId": 3}],
        web=[{"tvdbId": 88, "title": "Other Thing", "year": 2023}])
    w.movies, w.url = w.radarr.movies, w.radarr.url
    monkeypatch.setattr(service, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(service.asyncio, "sleep", lambda s: real_sleep(0.01))
    for module in (arr, importing):
        monkeypatch.setattr(module, "time", NS(sleep=lambda s: None, monotonic=time.monotonic))

    def drop(sonarr=True, more=()):
        d = service.Drop(w.tg, 1, [w.radarr.arr, *([w.sonarr.arr] if sonarr else []), *(m.arr for m in more)], 0)
        if d.state.d["baseline"] is None:
            d.state.d["baseline"] = 10
        for a in d.apps:
            a.forget()
        return d
    w.drop = drop
    yield w
    for s in w.servers:
        s.shutdown()


def forward(w, drop, mid, name, size=5):
    w.tg.messages.append(NS(id=mid, message="", document=1, media=1,
                            file=NS(name=name, mime_type="video/x-matroska", ext=".mkv", size=size)))

    async def go():
        drop.wake, drop.asking = asyncio.Event(), asyncio.Lock()      # these belong to one event loop
        await drop.catch_up()
        worker = asyncio.ensure_future(drop.worker())
        for _ in range(2000):
            if not drop.queued:
                break
            await real_sleep(0.01)
        worker.cancel()
        assert not drop.queued
    asyncio.run(go())
