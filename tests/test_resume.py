"""Downloads that go on where they stopped. The file must come out exactly the same, whatever happened."""
import asyncio
import hashlib
import os
import random
import time
from types import SimpleNamespace as NS

import pytest
from fakes import real_sleep
from telethon import TelegramClient
from telethon.sessions import MemorySession
from telethon.tl import types

from telegarr import storage
from telegarr.storage import CHUNK, REWIND, drop_parts, resume_at

MB = 1024**2
FILM = random.Random(7).randbytes(50 * MB + 12345)
EVEN = FILM[:48 * MB]                                 # ends exactly at the end of a piece


class Line:
    """Telegram's side of a download: answers like the real server, and can break."""

    def __init__(self, data):
        self.data, self.asked, self.breaks = data, [], []

    async def answer(self, sender, request, **_):
        await real_sleep(0.0005)
        assert request.offset % 4096 == 0 and request.limit % 4096 == 0
        self.asked.append(request.offset)
        if self.breaks and len(self.asked) >= self.breaks[0]:
            self.breaks.pop(0)
            self.asked.append("broken")
            raise ConnectionError("gone")
        return types.upload.File(types.storage.FileMkv() if hasattr(types.storage, "FileMkv") else types.storage.FileUnknown(),
                                 0, self.data[request.offset:request.offset + request.limit])


def telegram(world, data, *names):
    """The world, but with Telethon's own download code."""
    line = Line(data)

    async def go():
        client = TelegramClient(MemorySession(), 1, "x")
        client._call = line.answer
        client._sender = object()
        client.session._dc_id = 2
        return client
    client = asyncio.new_event_loop().run_until_complete(go())
    document = types.Document(id=555, access_hash=1, file_reference=b"", date=None, mime_type="video/x-matroska",
                              size=len(data), dc_id=2, attributes=[types.DocumentAttributeFilename("x.mkv")])
    media = types.MessageMediaDocument(document=document)
    world.tg.download_media = lambda m, file, progress_callback: client.download_media(
        m.media, file=file, progress_callback=progress_callback)
    world.tg.iter_download = client.iter_download
    for i, name in enumerate(names):
        world.tg.messages.append(NS(id=11 + i, message="", document=document, media=media, file=NS(
            name=name, mime_type="video/x-matroska", ext=".mkv", size=len(data))))
    return line


@pytest.fixture
def kept(world, monkeypatch):
    """What reaches Radarr, as a checksum."""
    got = {}
    real = os.remove

    def remove(path):
        got[os.path.basename(path)] = hashlib.sha256(open(path, "rb").read()).hexdigest()
        real(path)
    monkeypatch.setattr("fakes.os.remove", remove)
    return got


async def work(d, until=None):
    d.wake, d.asking, d.going = asyncio.Event(), asyncio.Lock(), asyncio.Event()
    d.going.set()
    await d.catch_up()
    worker = asyncio.ensure_future(d.worker())
    for _ in range(20000):
        if until() if until else not d.queued:
            break
        await real_sleep(0.001)
    else:
        raise AssertionError("it never finished")
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.parametrize("data", [FILM, EVEN], ids=["odd", "even"])
def test_goes_on_after_a_broken_connection(world, kept, data):
    line = telegram(world, data, "Known 2024.mkv")
    line.breaks = [200, 230]
    asyncio.run(work(world.drop()))
    assert kept == {"Known 2024.mkv": hashlib.sha256(data).hexdigest()}
    starts = [line.asked[i + 1] for i, x in enumerate(line.asked) if x == "broken"]
    assert starts[0] == (199 * CHUNK // 4 - REWIND) // CHUNK * CHUNK and starts[1] > starts[0]
    assert line.asked.count(0) == 1                   # the start was only fetched once


def test_goes_on_after_a_restart(world, kept):
    line = telegram(world, FILM, "Known 2024.mkv")
    asyncio.run(work(world.drop(), lambda: len(line.asked) > 200))
    part, = (world.root / "movies/.incoming").glob("*.part")
    assert part.name == "11-555.part" and kept == {}
    with part.open("ab") as f:
        f.write(b"\0" * 99999)                         # the end was garbled when the power went
    line.asked.clear()
    d = world.drop()
    asyncio.run(work(d))
    assert line.asked[0] > 15 * MB and kept == {"Known 2024.mkv": hashlib.sha256(FILM).hexdigest()}
    assert not list((world.root / "movies/.incoming").iterdir())


def test_try_again_goes_on_and_dismiss_cleans_up(world, kept):
    line = telegram(world, FILM, "Known 2024.mkv")
    d = world.drop()
    line.breaks = [200] + [1] * 9
    asyncio.run(work(d))
    assert "failed after 3 tries" in world.tg.last(11)
    parts = world.root / "movies/.incoming"
    assert len(list(parts.iterdir())) == 1
    line.breaks, line.asked = [], []

    async def again():
        d.asking = asyncio.Lock()
        await d.retry(11)
        await work(d)
    asyncio.run(again())
    assert line.asked[0] > 0 and kept == {"Known 2024.mkv": hashlib.sha256(FILM).hexdigest()}

    world.movies[0]["hasFile"] = False
    line = telegram(world, FILM)
    world.tg.messages.append(NS(**{**vars(world.tg.messages[0]), "id": 12}))
    line.breaks = [200] + [1] * 9
    asyncio.run(work(d))
    assert len(list(parts.iterdir())) == 1
    asyncio.run(d.dismiss(12))
    assert not list(parts.iterdir())


def test_another_file_never_continues_the_old_one(world, kept):
    line = telegram(world, FILM, "Known 2024.mkv")
    asyncio.run(work(world.drop(), lambda: len(line.asked) > 200))
    new = FILM[::-1]
    world.tg.messages.clear()                         # the message was edited and holds another video now
    line = telegram(world, new, "Known 2024.mkv")
    world.tg.messages[0].document.id = 556
    asyncio.run(work(world.drop()))
    assert line.asked[0] == 0 and kept == {"Known 2024.mkv": hashlib.sha256(new).hexdigest()}


def test_starts_over_when_going_on_keeps_failing(world, kept):
    line = telegram(world, FILM, "Known 2024.mkv")
    asyncio.run(work(world.drop(), lambda: len(line.asked) > 200))

    def refuse(*a, **k):
        raise ValueError("not possible")
    world.tg.iter_download = refuse
    line.asked.clear()
    asyncio.run(work(world.drop()))
    assert line.asked[0] == 0 and kept == {"Known 2024.mkv": hashlib.sha256(FILM).hexdigest()}


def test_cancel_leaves_nothing(world, kept):
    line = telegram(world, FILM, "Known 2024.mkv")
    d = world.drop()

    async def go():
        t = asyncio.ensure_future(work(d))
        while len(line.asked) < 50:
            await real_sleep(0.001)
        await d.cancel(11)
        await t
    asyncio.run(go())
    assert kept == {} and not list((world.root / "movies/.incoming").iterdir())


def test_what_can_be_kept(tmp_path):
    part = tmp_path / "x"
    assert resume_at(part, 100 * MB) == 0
    for have, size, want in ((10 * MB, 100 * MB, 6 * MB), (10 * MB + 5, 100 * MB, 6 * MB), (3 * MB, 100 * MB, 0),
                             (10 * MB, 0, 0), (10 * MB, 9 * MB, 0)):
        with part.open("wb") as f:
            f.truncate(have)
        assert resume_at(part, size) == want


def test_forgotten_parts_are_swept(tmp_path):
    assert storage.prepare_folder(str(tmp_path)) is None
    old = time.time() - 9999
    for name in ("11-5.part", "12-5.part", "13.part", "move-14-5.part", "15-5.part"):
        (tmp_path / ".incoming" / name).write_text("x")
        if not name.startswith("15"):
            os.utime(tmp_path / ".incoming" / name, (old, old))
    drop_parts([tmp_path, tmp_path / "gone"], keep={11})
    assert sorted(p.name for p in (tmp_path / ".incoming").iterdir()) == ["11-5.part", "15-5.part"]
