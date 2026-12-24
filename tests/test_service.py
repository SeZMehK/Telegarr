"""The whole path from a forwarded message to an import, with a fake Telegram and Radarr/Sonarr."""
import asyncio
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fakes import forward, real_sleep

from telegarr import service, setup, storage
from telegarr.arr import guess_title, search


@pytest.mark.parametrize("name,want", [
    ("[AB] Known (2024) 1080p.mkv", "Imported: Known (2024)"),
    ("@Ch - Advventures (2026) HD.mkv", "Imported: Adventures (2026) (close spelling"),
    ("Has Fille (2020).mkv", "already has a file"),
    ("Nope (2021).mkv", "isn't in Radarr"),
    ("NoYear.mkv", "no year"),
    ("Known Reject 2024.mkv", "won't import it: Not an upgrade"),
    ("Known Stuck 2024.mkv", "didn't move"),
    ("Real.Show.S01E09.mkv", "already has a file"),
    ("Real.Show.S01E05.mkv", "Imported: Real Show S01E05"),
    ("Reel Show S01E06.mkv", "Imported: Real Show S01E05 (close spelling"),
    ("Reel Show S01E09.mkv", "already has a file"),
    ("Reel Show S01E99.mkv", "couldn't work out which episode"),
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
    storage.tidy([str(base)])
    assert sorted(p.name for p in base.iterdir()) == [".incoming", ".telegarr-storage", "full"]


def test_setup_refuses_unmounted_parent(tmp_path):
    assert "mounted" in storage.prepare_folder(str(tmp_path / "missing/folder"))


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


@pytest.mark.parametrize("name", ["Known (2024) 2160p.mkv", "Knownn (2024).mkv", "Real.Show.S01E09.mkv", "Reel Show S01E09.mkv"])
def test_automatic_imports_never_replace_a_file(world, name):
    """Even when Radarr or Sonarr has no objection because it thinks the new file is better."""
    world.movies[0]["hasFile"] = True
    d = world.drop()
    forward(world, d, 11, name)
    assert world.imports == []
    assert "never replaces" in world.tg.last(11)
    assert d.view()["attention"][0]["downloaded"]


def test_history_and_attention(world):
    d = world.drop()
    forward(world, d, 11, "Nope (2021).mkv")
    forward(world, d, 12, "Known 2024.mkv")
    v = d.view()
    assert [a["id"] for a in v["attention"]] == [11] and v["attention"][0]["guess"] == "Nope"
    assert v["history"][0]["title"] == "Known (2024)" and v["history"][0]["how"] == "Exact name"
    assert world.drop().view() == v                   # both survive a restart
    world.movies.append({"id": 4, "title": "Nope", "year": 2021})
    forward(world, d, 13, "Nope (2021).mkv")          # forwarding it again settles the first one
    assert d.view()["attention"] == []


def test_cancel(world):
    d = world.drop()
    started = asyncio.Event()

    async def slow(msg, file, progress_callback):
        file.write(b"1")
        started.set()
        await real_sleep(30)
    world.tg.download_media = slow
    for i in (11, 12):
        world.tg.messages.append(NS(id=i, message="", document=1, media=1, file=NS(
            name=f"Known {i} 2024.mkv", mime_type="video/x-matroska", ext=".mkv", size=5)))

    async def go():
        await d.catch_up()
        worker = asyncio.ensure_future(d.worker())
        await started.wait()
        await d.cancel(12)                            # still queued
        await d.cancel(11)                            # downloading
        while d.queued:
            await real_sleep(0.01)
        with pytest.raises(service.Refused):
            await d.cancel(11)
        assert not worker.done()
        worker.cancel()
    asyncio.run(go())
    assert world.tg.last(11).startswith("Cancelled") and world.tg.last(12).startswith("Cancelled")
    assert not list((world.root / "movies/.incoming").iterdir())
    assert {11, 12} <= set(world.drop().state.d["done"])


def test_new_channel_starts_fresh(world):
    d = world.drop()
    forward(world, d, 11, "Known 2024.mkv")
    d.state.use_channel(-1001, 50)                    # state from 0.1.x: no channel noted yet
    assert d.state.d["baseline"] == 10 and 11 in d.state.d["done"]
    d.state.use_channel(-1002, 3)
    assert d.state.d["baseline"] == 3 and d.state.d["done"] == [] and d.state.d["history"]


def test_search_and_guess():
    movies = [{"title": "Other"}, {"title": "The Known World"}, {"title": "Known"}, {"title": "Knowm"}]
    assert [m["title"] for m in search(movies, "known")] == ["Known", "The Known World", "Knowm"]
    assert guess_title("[AB] Real.Show.S01E05.1080p") == "Real Show"
    assert guess_title("Some.Movie.(2021).1080p") == "Some Movie"


def test_never_imports_a_library_file(world):
    """Whatever Radarr or Sonarr answers, only Telegarr's own downloads are ever imported."""
    app = world.drop().apps["Radarr"]
    for path in ("/library/Movie/old.mkv", "/app/movies-old/x.mkv", "/app/movies/../../library/x.mkv"):
        with pytest.raises(service.Attention, match="outside the download folder"):
            app.do_import([{"path": path, "movieId": 1}])
    assert world.imports == []


def test_speed_and_time_left(monkeypatch):
    clock = NS(now=100.0)
    monkeypatch.setattr(service, "time", NS(monotonic=lambda: clock.now))
    mb = 2 ** 20
    j = service.Job(1, "Movie 2024", ".mkv", 100 * mb)
    assert j.view()["speed"] is None                          # not started
    j.stage = "downloading"
    j.progress(0)
    clock.now += 1
    j.progress(2 * mb)
    assert j.view()["speed"] is None                          # too early to tell
    for _ in range(19):
        clock.now += 1
        j.progress(j.got + 2 * mb)
    v = j.view()
    assert abs(v["speed"] - 2 * mb) < 1000 and v["eta"] == 30
    for _ in range(20):                                       # now slower: old seconds stop counting
        clock.now += 1
        j.progress(j.got + mb // 2)
    assert abs(j.view()["speed"] - mb / 2) < 1000
    clock.now += 60                                           # nothing arrives
    assert j.view()["speed"] < 100_000
    clock.now += 100_000
    v = j.view()
    assert v["speed"] < 1024 and v["eta"] is None
    j.progress(0)                                             # a new try starts over
    assert j.view()["speed"] is None
    j.stage = "importing"
    assert j.view()["speed"] is None and j.view()["eta"] is None
