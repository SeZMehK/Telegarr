"""The whole path from a forwarded message to an import, with a fake Telegram and Radarr/Sonarr."""
import asyncio
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fakes import forward, real_sleep

from telegarr import importing, service, setup, storage
from telegarr.config import app_list, now_open, set_apps
from telegarr.matching import guess_title, search


@pytest.mark.parametrize("name,want", [
    ("[AB] Known (2024) 1080p.mkv", "Imported: Known (2024)"),
    ("@Ch - Advventures (2026) HD.mkv", "Imported: Adventures (2026) (close spelling"),
    ("Has Fille (2020).mkv", "You already have Has File (2020)"),
    ("Nope (2021).mkv", "Nope isn't in Radarr yet"),
    ("NoYear.mkv", "no year"),
    ("Known Reject 2024.mkv", "won't import it: Not an upgrade"),
    ("Known Stuck 2024.mkv", "didn't move"),
    ("Real.Show.S01E09.mkv", "You already have Real Show S01E09"),
    ("Real.Show.S01E05.mkv", "Imported: Real Show S01E05"),
    ("Reel Show S01E05.mkv", "Imported: Real Show S01E05 (close spelling"),
    ("Reel Show S01E09.mkv", "You already have Real Show S01E09"),
    ("Reel Show S01E99.mkv", "doesn't list that episode"),
    ("Other Thing S01E01.mkv", "Other Thing isn't in Sonarr yet")])
def test_import(world, name, want):
    forward(world, world.drop(), 11, name)
    assert want in world.tg.last(11)


def test_nothing_is_downloaded_before_the_answer(world):
    d = world.drop()
    for i, name in enumerate(("Nope (2021).mkv", "Has File (2020).mkv", "NoYear.mkv", "Other Thing S01E01.mkv")):
        forward(world, d, 11 + i, name)
    assert world.tg.downloads == 0
    waiting = {a["id"]: a for a in d.view()["attention"]}
    assert [waiting[i]["reason"] for i in (11, 12, 13, 14)] == ["missing", "have", "unclear", "missing"]
    assert waiting[14]["kind"] == "sonarr" and not waiting[11]["downloaded"]


def test_shows_both_copies(world):
    d = world.drop()
    forward(world, d, 11, "Has File 2020 1080p.mkv", size=3 * 2**30)
    a = d.view()["attention"][0]
    assert a["match"]["current"] == "WEBDL-720p, 1.50 GB" and a["new"] == "WEBDL-1080p, 3.00 GB"
    forward(world, d, 12, "Real.Show.S01E09.mkv", size=3 * 2**30)
    assert d.view()["attention"][0]["match"]["current"] == "HDTV-720p, 700 MB"


def test_forward_again_does_not_download_twice(world):
    d = world.drop()
    forward(world, d, 11, "Known Reject 2024.mkv")
    world.movies[3]["title"] = "Other"                # now it only comes close to something else
    world.movies.append({"id": 6, "title": "Known Rejekt", "year": 2024})
    d.apps[0].forget()
    forward(world, d, 12, "Known Reject 2024.mkv")
    assert world.tg.last(12).startswith("Imported: Known Rejekt (2024)")
    assert world.tg.downloads == 1


def test_different_file_with_same_name_is_not_overwritten(world):
    d = world.drop()
    forward(world, d, 11, "Known Reject 2024.mkv")
    forward(world, d, 12, "Known Reject 2024.mkv", size=9)
    assert "different file" in world.tg.last(12)
    assert (world.root / "movies/Known Reject 2024/Known Reject 2024.mkv").read_bytes() == b"12345"


def test_downloads_first_when_the_only_app_is_away(world):
    world.errors = 3                                  # all tries of the first check
    forward(world, world.drop(), 11, "Known 2024.mkv")
    assert world.tg.last(11) == "Imported: Known (2024)"
    world.errors = 3
    d = world.drop()
    forward(world, d, 12, "Nope (2021).mkv")
    a = d.view()["attention"][0]
    assert a["reason"] == "missing" and a["downloaded"] and world.tg.downloads == 2


def test_import_that_worked_but_got_no_answer(world):
    world.lose_answer = True
    forward(world, world.drop(), 11, "Known 2024.mkv")
    assert world.tg.last(11) == "Imported: Known (2024)" and len(world.imports) == 1


def test_got_a_file_while_it_waited(world):
    d = world.drop()

    async def go():
        world.tg.messages.append(NS(id=11, message="", document=1, media=1, file=NS(
            name="Known 2024.mkv", mime_type="video/x-matroska", ext=".mkv", size=5)))
        await d.catch_up()
        while d.checking:
            await real_sleep(0.01)
        assert d.view()["queue"][0]["label"] == "Known (2024)"
        world.movies[0]["hasFile"] = True
        worker = asyncio.ensure_future(d.worker())
        while d.queued:
            await real_sleep(0.01)
        worker.cancel()
    asyncio.run(go())
    assert "already have" in world.tg.last(11) and world.tg.downloads == 0


# ---------------------------------------------------------------- several Radarrs and Sonarrs

def test_finds_the_app_that_has_it(world):
    more = world.start("radarr", "extra", movies=[{"id": 1, "title": "Nope", "year": 2021}])
    d = world.drop(more=[more])
    forward(world, d, 11, "Nope (2021).mkv")
    forward(world, d, 12, "Known 2024.mkv")
    assert [f["path"].split("/")[2] for i in world.imports for f in i["files"]] == ["extra", "movies"]
    assert [h["app"] for h in d.view()["history"]] == ["Radarr", "Radarr extra"]


def test_asks_when_two_have_it(world):
    more = world.start("radarr", "extra", movies=[{"id": 9, "title": "Known", "year": 2024, "hasFile": True}])
    d = world.drop(more=[more])
    forward(world, d, 11, "Known 2024.mkv")
    a = d.view()["attention"][0]
    assert a["reason"] == "where" and [(o["app"], o["ids"], o["has_file"]) for o in a["options"]] == [
        ("radarr", {"movie": 1}, False), ("radarr-extra", {"movie": 9}, True)]
    assert world.tg.downloads == 0


def test_one_of_several_away(world):
    more = world.start("radarr", "extra")
    world.errors = 99
    d = world.drop(more=[more])
    forward(world, d, 11, "Known 2024.mkv")
    assert "Couldn't check your libraries" in world.tg.last(11) and world.tg.downloads == 0


def test_anime_names(world):
    more = world.start("sonarr", "extra", series=[{"id": 1, "title": "Sky Pals", "year": 2025, "seriesType": "anime"}],
                       episodes=[{"id": 4, "seriesId": 1, "seasonNumber": 2, "episodeNumber": 1, "absoluteEpisodeNumber": 13}])
    d = world.drop(more=[more])
    forward(world, d, 11, "[Group] Sky Pals - 13 [1080p].mkv")
    assert world.tg.last(11) == "Imported: Sky Pals S02E01"
    forward(world, d, 12, "Sky Pals - 13 The Movie (2024).mkv")        # a movie, whatever Sonarr thinks
    assert "isn't in Radarr" in world.tg.last(12)


def test_nickname_never_beats_the_real_title(world):
    """Sonarr can know a name as another show's nickname."""
    world.sonarr.series.insert(0, {"id": 8, "title": "Unreal", "year": 2001, "aliases": ["Real Show"]})
    world.sonarr.episodes.append({"id": 70, "seriesId": 8, "seasonNumber": 1, "episodeNumber": 5})
    forward(world, world.drop(), 11, "Real.Show.S01E05.mkv")
    assert world.tg.last(11) == "Imported: Real Show S01E05"


def test_two_shows_with_one_name(world):
    world.sonarr.series.append({"id": 8, "title": "Real Show", "year": 2001})
    forward(world, world.drop(), 11, "Real.Show.S01E05.mkv")
    assert "more than one show called Real Show" in world.tg.last(11) and world.imports == []


def test_picking_moves_the_file_to_the_other_app(world):
    more = world.start("radarr", "extra", movies=[{"id": 9, "title": "Else", "year": 2024}])
    d = world.drop(more=[more])
    forward(world, d, 11, "Known Reject 2024.mkv")

    async def go():
        await d.pick(11, "radarr-extra", {"movie": 9})
        while d.busy:
            await real_sleep(0.01)
    asyncio.run(go())
    assert world.imports[-1]["files"][0]["path"] == "/app/extra/Known Reject 2024/Known Reject 2024.mkv"
    assert not (world.root / "movies/Known Reject 2024").exists() and world.tg.downloads == 1


def test_a_choice_survives_a_restart(world):
    d = world.drop()
    forward(world, d, 11, "Has File (2020).mkv")

    async def go():
        with pytest.raises(service.Ask):
            await d.pick(11, "radarr", {"movie": 3})
        await d.pick(11, "radarr", {"movie": 3}, replace=True)
        assert [j.id for j in d.pending] == [11]
    asyncio.run(go())
    d = world.drop()                                  # restarted before the download
    forward(world, d, 12, "Known 2024.mkv")
    assert world.tg.last(11) == "Imported: Has File (2020) (you picked it)"
    assert d.state.d["choices"] == {} and d.view()["attention"] == []


def test_removed_app(world):
    d = world.drop()
    d.state.d["choices"]["11"] = {"app": "gone", "ids": {"movie": 1}, "how": "You picked it", "label": "x"}
    forward(world, d, 11, "Known 2024.mkv")
    assert "no longer set up" in world.tg.last(11)


def test_state_from_the_previous_version(world):
    import json
    service.STATE.write_text(json.dumps({"channel": 1, "baseline": 10, "done": [11], "status": {}, "attention": {
        "11": {"stem": "Nope (2021)", "ext": ".mkv", "size": 5, "app": "Radarr", "why": "x", "downloaded": True, "at": 1}},
        "history": [{"title": "A", "app": "Sonarr", "how": "Exact name", "file": "a", "at": 1}]}))
    v = world.drop().view()
    assert v["attention"][0]["app"] == "radarr" and v["attention"][0]["reason"] == "unclear"
    assert v["history"][0]["kind"] == "sonarr"


def test_old_settings_become_apps():
    cfg = {"radarr_url": "http://r", "radarr_key": "k", "radarr_local_dir": "/m", "radarr_app_dir": "/a"}
    one = {"id": "radarr", "name": "Radarr", "kind": "radarr", "url": "http://r", "key": "k", "local_dir": "/m", "app_dir": "/a"}
    assert app_list(cfg) == [one]
    set_apps(cfg, [one, {**one, "id": "b", "url": "http://b"}])
    assert cfg["radarr_url"] == "http://r" and len(app_list(cfg)) == 2
    set_apps(cfg, [])
    assert "radarr_url" not in cfg and app_list(cfg) == []


def test_adding_never_searches(world):
    new = importing.add_title(world.radarr.arr, 77, "/media/Two", 4)
    assert importing.add_title(world.radarr.arr, 77, "/media/Two", 4) == new      # twice is harmless
    importing.add_title(world.sonarr.arr, 88, "/media/One", 6, "all", "anime")
    movie, show = world.radarr.added[0], world.sonarr.added[0]
    assert len(world.radarr.added) == 1 and movie["rootFolderPath"] == "/media/Two" and movie["monitored"] is False
    assert movie["addOptions"]["searchForMovie"] is False and show["addOptions"]["searchForMissingEpisodes"] is False
    assert show["seriesType"] == "anime" and show["monitored"] and show["addOptions"]["monitor"] == "all"
    with pytest.raises(service.Attention):
        importing.add_title(world.radarr.arr, 77, "/etc", 4)


# ----------------------------------------------------------------

def test_retry_and_give_up(world):
    d = world.drop()
    world.tg.broken = 1
    forward(world, d, 11, "Known 2024.mkv")
    assert world.tg.last(11).startswith("Imported")
    world.tg.broken = 9
    world.movies[0]["hasFile"] = False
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


def test_tidy_only_removes_its_own_empty_folders(world):
    base = Path(world.root / "movies")
    for n in ("empty", "full", "new", "Watch", "Books/New"):
        (base / n).mkdir(parents=True)
    (base / "full/keep.mkv").write_text("x")
    for n in ("empty", "full", "Watch", "Books/New", "Books"):
        os.utime(base / n, (0, 0))
    assert storage.tidy([str(base)], ["empty", "full", "new", "gone"]) == ["empty", "gone"]
    assert sorted(p.name for p in base.iterdir()) == [".incoming", ".telegarr-storage", "Books", "Watch", "full", "new"]
    assert (base / "Books/New").is_dir()
    (base / ".telegarr-storage").unlink()                              # not mounted: nothing is settled
    assert storage.tidy([str(base)], ["gone"]) == []


def test_folders_it_made_are_remembered(world):
    d, base = world.drop(), Path(world.root / "movies")
    (base / "Known 2024").mkdir()                                      # somebody else's, with the same name
    forward(world, d, 11, "Known 2024.mkv")
    assert d.state.d["folders"] == []
    os.utime(base / "Known 2024", (0, 0))
    forward(world, d, 12, "Adventures 2026.mkv")                       # imported: its folder is gone at once
    assert not (base / "Adventures 2026").exists() and (base / "Known 2024").is_dir()
    assert d.state.d["folders"] == []


def left_behind(d, base, name):
    (base / name).mkdir()
    os.utime(base / name, (0, 0))
    d.state.d["folders"].append(name)


def test_empty_folders_go_without_a_new_video(world, monkeypatch):
    d, base = world.drop(), Path(world.root / "movies")
    left_behind(d, base, "Left 2020")
    (base / "Other").mkdir()
    os.utime(base / "Other", (0, 0))
    seen = []

    async def nap(seconds):
        seen.append(seconds)
        if len(seen) > 1:
            raise asyncio.CancelledError
    monkeypatch.setattr("telegarr.service.asyncio.sleep", nap)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(d.watcher())
    assert seen[0] == 600 and not (base / "Left 2020").exists() and (base / "Other").is_dir()
    assert d.state.d["folders"] == []


def test_a_video_that_begins_meanwhile_keeps_its_place(world, monkeypatch):
    d = world.drop()
    d.state.d["folders"] = ["Known 2024"]                              # noted, but its folder isn't made yet
    d.active = NS(stem="Known 2024")
    asyncio.run(d.tidy_idle())
    assert d.state.d["folders"] == ["Known 2024"]
    asyncio.run(d.tidy_up(d.state.d["folders"]))                       # it began while we were looking
    assert d.state.d["folders"] == ["Known 2024"]


def test_a_folder_with_something_else_in_it_stays(world):
    d, base = world.drop(), Path(world.root / "movies")
    d.state.d["folders"] = ["Known 2024"]
    (base / "Known 2024").mkdir()
    (base / "Known 2024/notes.txt").write_text("x")
    forward(world, d, 11, "Known 2024.mkv")
    assert (base / "Known 2024/notes.txt").exists() and d.state.d["folders"] == ["Known 2024"]


def test_setup_refuses_unmounted_parent(tmp_path):
    assert "mounted" in storage.prepare_folder(str(tmp_path / "missing/folder"))


def test_setup_questions(world, monkeypatch, capsys):
    answers = iter(["y", world.url, str(world.root / "nope/x"), str(world.root / "movies"), "/app/movies"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(setup.getpass, "getpass", lambda _: "secret")
    cfg = {}
    setup.ask_app(cfg, "radarr", "movies")
    assert app_list(cfg)[0]["key"] == "secret" and cfg.pop("apps")
    assert cfg == {"radarr_url": world.url, "radarr_key": "secret",
                   "radarr_local_dir": str(world.root / "movies"), "radarr_app_dir": "/app/movies"}
    out = capsys.readouterr().out
    assert "Radarr sees it too" in out and "Is the storage mounted?" in out and "secret" not in out


@pytest.mark.parametrize("name", ["Known (2024) 2160p.mkv", "Has Fille (2020).mkv", "Real.Show.S01E09.mkv", "Reel Show S01E09.mkv"])
def test_automatic_imports_never_replace_a_file(world, name):
    """Even when Radarr or Sonarr has no objection because it thinks the new file is better."""
    world.movies[0]["hasFile"] = True
    d = world.drop()
    forward(world, d, 11, name)
    assert world.imports == []
    assert "never replaces" in world.tg.last(11) and world.tg.downloads == 0


def test_history_and_attention(world):
    d = world.drop()
    forward(world, d, 11, "Nope (2021).mkv")
    forward(world, d, 12, "Known 2024.mkv")
    v = d.view()
    assert [a["id"] for a in v["attention"]] == [11] and v["attention"][0]["guess"] == "Nope"
    assert v["history"][0]["title"] == "Known (2024)" and v["history"][0]["how"] == "Exact name"
    assert world.drop().view() == v                   # both survive a restart
    world.movies.append({"id": 6, "title": "Nope", "year": 2021})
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
            name=f"Known 2024 {i}.mkv", mime_type="video/x-matroska", ext=".mkv", size=5)))

    async def go():
        await d.catch_up()
        worker = asyncio.ensure_future(d.worker())
        await started.wait()
        while d.checking:
            await real_sleep(0.01)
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
    app = world.drop().apps[0]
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


# ---------------------------------------------------------------- groups, remembered names, watching

def season(world, d, show="Other Thing", numbers=(1, 2), first=11):
    for i, n in enumerate(numbers):
        forward(world, d, first + i, f"{show} S01E{n:02}.mkv")


async def finish(d):
    d.wake, d.asking = asyncio.Event(), asyncio.Lock()
    worker = asyncio.ensure_future(d.worker())
    while d.queued or d.busy:
        await real_sleep(0.01)
    worker.cancel()


def alerts(d):
    out = []
    d.notifier = NS(event=lambda *a: out.append(a))
    return out


def test_one_answer_for_a_whole_show(world):
    d = world.drop()
    seen = alerts(d)
    season(world, d, "Reality Shw", (5, 9, 42))
    v = d.view()["attention"]
    assert len({a["group"] for a in v}) == 1 and v[0]["group"] and len(seen) == 1

    async def go():
        assert await d.use_show([11, 12, 13], "sonarr", 5) == "Real Show"
        await finish(d)
    asyncio.run(go())
    left = {a["id"]: a for a in d.view()["attention"]}
    assert world.tg.last(11) == "Imported: Real Show S01E05 (remembered name)"
    assert left[12]["reason"] == "have" and left[13]["reason"] == "unclear" and left[13]["group"] == "number/realityshw"
    assert len(world.imports) == 1                    # the one with a file wasn't replaced
    world.sonarr.episodes.append({"id": 20, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 6})
    d = world.drop()                                  # still known after a restart
    forward(world, d, 14, "[MS] Reality.Shw.S01E06.1080p.mkv")
    assert world.tg.last(14) == "Imported: Real Show S01E06 (remembered name)"
    d.forget_name("realityshw")
    forward(world, d, 15, "Reality Shw S01E07.mkv")
    assert "isn't in Sonarr" in world.tg.last(15)


def test_different_shows_are_not_grouped(world):
    d = world.drop()
    season(world, d, "Other Thing", (1,))
    season(world, d, "Third Thing", (1,), 12)
    forward(world, d, 13, "Nope (2021).mkv")
    groups = [a["group"] for a in d.view()["attention"]]
    assert groups[0] is None and len(set(groups)) == 3


@pytest.mark.parametrize("episode,known", [(7, True), (9, False)])
def test_a_pick_is_remembered_only_when_the_numbers_agree(world, episode, known):
    world.sonarr.episodes[1]["hasFile"] = False
    d = world.drop()
    season(world, d, "Reality Shw", (5,))

    async def go():
        await d.pick(11, "sonarr", {"show": 5, "episodes": [episode]})
        await finish(d)
    asyncio.run(go())
    assert bool(d.state.d["names"]) is known


def test_keep_checking(world):
    d = world.drop()
    seen = alerts(d)
    world.sonarr.web.clear()
    season(world, d)

    async def go():
        assert await d.watch([11, 12], "sonarr", "Other Thing") is None
        await d.look_for_titles()                     # not due yet
        world.sonarr.web += [{"tvdbId": 5, "title": "Another Thing Entirely", "year": 2026}]
        for a in d.state.d["attention"].values():
            a["watch"]["next"] = 0
        await d.look_for_titles()                     # nothing that is clearly it
        assert len(seen) == 1 and all(a["watch"]["next"] > time.time() for a in d.view()["attention"])
        world.sonarr.web += [{"tvdbId": 88, "title": "Other Thing", "year": 2026}]
        world.errors = 1                              # Sonarr is away for a moment
        for a in d.state.d["attention"].values():
            a["watch"]["next"] = 0
        await d.look_for_titles()
        assert len(seen) == 1 and all(a["watch"] for a in d.view()["attention"])
        for a in d.state.d["attention"].values():
            a["watch"]["next"] = 0
        await d.look_for_titles()
    asyncio.run(go())
    assert len(seen) == 2 and seen[1][2] == "Other Thing (2026)" and "can be added" in seen[1][3]
    assert all(a["found"]["title"] == "Other Thing" and not a["watch"] for a in d.view()["attention"])
    assert world.sonarr.added == [] and world.tg.downloads == 0
    forward(world, d, 13, "Other Thing S01E03.mkv")   # a later episode joins in
    assert len({a["group"] for a in d.view()["attention"]}) == 1 and d.view()["attention"][0]["found"] and len(seen) == 2


def test_watching_goes_on_after_trying_again(world):
    d = world.drop()
    world.sonarr.web.clear()
    season(world, d, numbers=(1,))

    async def go():
        d.asking = asyncio.Lock()
        await d.watch([11], "sonarr", "Other Thing")
        await d.retry(11)
        await finish(d)
        assert d.view()["attention"][0]["watch"]["q"] == "Other Thing"
        d.unwatch([11])
        assert not d.view()["attention"][0]["watch"]
    asyncio.run(go())


# ---------------------------------------------------------------- queue controls

def put(world, *names):
    for i, n in enumerate(names):
        world.tg.messages.append(NS(id=11 + i, message="", document=1, media=1, file=NS(
            name=n, mime_type="video/x-matroska", ext=".mkv", size=5)))


def test_move_to_the_top_survives_a_restart(world):
    put(world, "Known 2024.mkv", "Adventures 2026.mkv", "Real.Show.S01E05.mkv")

    async def go(d, move):
        await d.catch_up()
        while d.checking:
            await real_sleep(0.01)
        if move:
            d.move_up(13)
        return [j.id for j in d.pending]
    assert asyncio.run(go(world.drop(), True)) == [13, 11, 12]
    d = world.drop()
    assert asyncio.run(go(d, False)) == [13, 11, 12]
    asyncio.run(finish(d))
    assert d.state.d["front"] == [] and [h["title"] for h in d.view()["history"]][-1] == "Real Show S01E05"


def test_pause_and_resume(world):
    put(world, "Known 2024.mkv", "Adventures 2026.mkv")
    d = world.drop()
    half = asyncio.Event()

    async def slow(msg, file, progress_callback):
        world.tg.downloads += 1
        file.write(b"12")
        half.set()
        await real_sleep(0.05)
        await progress_callback(2, 5)
        file.write(b"345")
        await progress_callback(5, 5)
    world.tg.download_media = slow

    async def go():
        await d.catch_up()
        worker = asyncio.ensure_future(d.worker())
        await half.wait()
        d.pause(True)
        await real_sleep(0.3)
        assert world.tg.last(11).startswith("Paused at 40%") and d.view()["held"] == "paused" and world.imports == []
        assert world.drop().held() == "paused"        # after a restart too
        d.pause(False)
        while d.queued:
            await real_sleep(0.01)
        worker.cancel()
    asyncio.run(go())
    assert world.tg.downloads == 2 and len(world.imports) == 2


def test_cancel_while_paused(world):
    put(world, "Known 2024.mkv")
    d = world.drop()

    async def slow(msg, file, progress_callback):
        d.pause(True)
        await progress_callback(2, 5)
    world.tg.download_media = slow

    async def go():
        await d.catch_up()
        worker = asyncio.ensure_future(d.worker())
        while not world.tg.last(11).startswith("Paused"):
            await real_sleep(0.01)
        await d.cancel(11)
        while d.queued:
            await real_sleep(0.01)
        worker.cancel()
    asyncio.run(go())
    assert world.tg.last(11).startswith("Cancelled") and not list((world.root / "movies/.incoming").iterdir())


def test_download_hours(world, monkeypatch):
    night = {"on": True, "from": "23:00", "to": "07:00"}
    assert [now_open(night, t) for t in ("22:59", "23:00", "03:00", "07:00")] == [False, True, True, False]
    day = {"on": True, "from": "09:00", "to": "17:00"}
    assert [now_open(day, t) for t in ("08:59", "09:00", "17:00")] == [False, True, False]
    assert now_open({**day, "on": False}, "03:00") and now_open(None, "03:00")

    monkeypatch.setattr(service, "now_open", lambda hours, at: False)
    put(world, "Known 2024.mkv", "Adventures 2026.mkv")
    d = world.drop()

    async def go():
        await d.catch_up()
        worker = asyncio.ensure_future(d.worker())
        await real_sleep(0.3)
        assert world.tg.downloads == 0 and d.view()["held"] == "hours"
        d.move_up(12, now=True)
        while 12 in d.queued:
            await real_sleep(0.01)
        await real_sleep(0.1)
        worker.cancel()
    asyncio.run(go())
    assert [h["title"] for h in d.view()["history"]] == ["Adventures (2026)"] and [j.id for j in d.pending] == [11]


# ---------------------------------------------------------------- episodes that aren't listed yet, dismissing, totals

def test_unlisted_episodes_are_tried_again(world):
    d = world.drop()
    seen = alerts(d)
    forward(world, d, 11, "Real.Show.S01E06.mkv")
    forward(world, d, 12, "Real.Show.S01E09.mkv")     # there is a file for this one: never touched
    a = d.state.d["attention"]["11"]
    assert a["unlisted"] and "unlisted" not in d.state.d["attention"]["12"]

    async def look(due=True):
        d.asking = asyncio.Lock()
        if due:
            d.state.d["attention"]["11"]["next"] = 0
        await d.look_for_episodes()
        await finish(d)
    asyncio.run(look(due=False))
    assert "looked" not in a and world.imports == []
    asyncio.run(look())
    assert a["looked"] and a["next"] > time.time() + 5 * 3600 and len(seen) == 2       # no new alert either
    world.errors = 9
    asyncio.run(look())
    assert time.time() < a["next"] < time.time() + 3700 and "11" in d.state.d["attention"]
    world.errors = 0
    world.sonarr.episodes.append({"id": 20, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 6, "hasFile": False})
    asyncio.run(look())
    assert world.tg.last(11) == "Imported: Real Show S01E06" and list(d.state.d["attention"]) == ["12"]


def test_an_unlisted_episode_that_got_a_file_elsewhere(world):
    d = world.drop()
    forward(world, d, 11, "Real.Show.S01E06.mkv")
    world.sonarr.episodes.append({"id": 20, "seriesId": 5, "seasonNumber": 1, "episodeNumber": 6, "hasFile": True})

    async def look():
        d.asking = asyncio.Lock()
        d.state.d["attention"]["11"]["next"] = 0
        await d.look_for_episodes()
        await finish(d)
    asyncio.run(look())
    assert d.view()["attention"][0]["reason"] == "have" and world.imports == [] and world.tg.downloads == 0


def test_dismiss_can_delete_the_download(world):
    d = world.drop()
    forward(world, d, 11, "Known Reject 2024.mkv")
    forward(world, d, 12, "Known Stuck 2024.mkv")
    folder = world.root / "movies"
    other = folder / "Known Reject 2024" / "mine.txt"
    other.write_text("not ours")
    assert asyncio.run(d.dismiss(11, delete=True)) is True
    assert other.exists() and not (folder / "Known Reject 2024/Known Reject 2024.mkv").exists()
    assert asyncio.run(d.dismiss(12)) is False                         # the file stays unless asked
    assert (folder / "Known Stuck 2024/Known Stuck 2024.mkv").exists() and d.view()["attention"] == []


def test_deleting_only_ever_touches_that_file(world, tmp_path):
    base = tmp_path / "movies"
    good = base / "A" / "A.mkv"
    good.parent.mkdir()
    good.write_bytes(b"12345")
    assert not storage.delete_video(base, good, 6)                     # another file with the same name
    outside = tmp_path / "library" / "B.mkv"
    outside.parent.mkdir()
    outside.write_bytes(b"12345")
    (base / "B").symlink_to(outside.parent)
    (base / "C").mkdir()
    (base / "C" / "C.mkv").symlink_to(outside)
    for target in (base / "B" / "B.mkv", base / "C" / "C.mkv", base / "A" / ".." / ".." / "library" / "B.mkv"):
        assert not storage.delete_video(base, target, 5)
    assert outside.exists()
    (base / storage.MARKER).unlink()                                   # the storage isn't really there
    assert not storage.delete_video(base, good, 5) and good.exists()


def test_totals(world):
    d = world.drop()
    forward(world, d, 11, "Known 2024.mkv")
    forward(world, d, 12, "Real.Show.S01E05.mkv")
    assert world.drop().view()["totals"] == {"radarr": 1, "sonarr": 1, "bytes": 10, "since": None}
    del d.state.d["totals"]                                            # as 0.10 left it
    d.state.save()
    t = world.drop().view()["totals"]
    assert (t["radarr"], t["sonarr"], t["bytes"]) == (1, 1, 0) and t["since"]
