"""Cancelled and dismissed videos in the history, and downloading something from it again."""
import asyncio

import pytest
from fakes import NS, forward, real_sleep

from telegarr.service import Refused


def add(world, mid, name, size=5):
    world.tg.messages.append(NS(id=mid, message="", document=1, media=1, file=NS(
        name=name, mime_type="video/x-matroska", ext=".mkv", size=size)))


def run(d, *steps):
    """Do the steps with the queue running, and wait until it is empty."""
    async def go():
        d.wake, d.asking = asyncio.Event(), asyncio.Lock()
        worker = asyncio.ensure_future(d.worker())
        try:
            for step in steps:
                await step()
            for _ in range(2000):
                if not d.queued:
                    return
                await real_sleep(0.01)
            raise AssertionError("still busy")
        finally:
            worker.cancel()
    asyncio.run(go())


def press(d, n=0):
    x = d.state.d["history"][n]
    return lambda: d.redownload(x["at"], x["title"])


def delete_file(world):
    """As if the movie was deleted in Radarr."""
    m = next(m for m in world.movies if m["title"] == "Known")
    m.pop("movieFile", None)
    m["hasFile"] = False


def cancelled(world, name="Known 2024.mkv", mid=11):
    d = world.drop()
    add(world, mid, name)

    async def go():
        d.pause(True)
        await d.catch_up()
        while d.checking:
            await real_sleep(0.01)
        await d.cancel(mid)
        d.pause(False)
    asyncio.run(go())
    return d


def test_cancelled_is_listed_but_not_counted(world):
    d = cancelled(world)
    x = d.view()["history"][0]
    assert (x["title"], x["app"], x["result"], x["how"], x["file"]) == (
        "Known (2024)", "Radarr", "cancelled", "Cancelled", "Known 2024.mkv")
    assert d.state.d["totals"]["radarr"] == 0 and d.state.d["totals"]["bytes"] == 0


def test_cancelled_while_downloading_is_listed_once(world):
    d = world.drop()
    add(world, 11, "Known 2024.mkv")
    started = asyncio.Event()

    async def slow(msg, file, progress_callback):
        started.set()
        await real_sleep(30)
    world.tg.download_media = slow
    run(d, d.catch_up, started.wait, lambda: d.cancel(11))
    assert [x["result"] for x in d.view()["history"]] == ["cancelled"]


def test_dismissed_is_listed(world):
    d = world.drop()
    forward(world, d, 11, "Other.Thing.S01E02.1080p.mkv")
    asyncio.run(d.dismiss(11))
    x = d.view()["history"][0]
    assert (x["title"], x["kind"], x["result"]) == ("Other Thing S01E02", "sonarr", "dismissed")


def test_cancelled_again(world):
    d = cancelled(world)
    run(d, press(d))
    h = d.view()["history"]
    assert [x.get("result") for x in h] == [None, "cancelled"] and h[0]["title"] == "Known (2024)"
    assert world.tg.downloads == 1 and d.state.d["totals"]["radarr"] == 1 and d.state.d["again"] == []


def test_imported_again_never_replaces(world):
    d = world.drop()
    forward(world, d, 11, "Has File 2020.mkv")                         # there is a file for it
    asyncio.run(d.dismiss(11))
    run(d, press(d))
    a = d.view()["attention"]
    assert [x["reason"] for x in a] == ["have"] and world.tg.downloads == 0


def test_imported_and_deleted_since(world):
    d = world.drop()
    forward(world, d, 11, "Known 2024.mkv")
    delete_file(world)
    run(d, press(d))
    assert world.tg.downloads == 2 and [x["title"] for x in d.view()["history"]] == ["Known (2024)"] * 2


def test_what_a_person_picked_is_used_again(world):
    d = world.drop()
    add(world, 11, "Strange Name.mkv")
    ids = {"movie": next(m["id"] for m in world.movies if m["title"] == "Known")}
    run(d, d.catch_up)
    run(d, lambda: d.pick(11, "radarr", ids))
    assert d.view()["history"][0]["title"] == "Known (2024)"
    delete_file(world)
    run(d, press(d))
    assert [x["how"] for x in d.view()["history"]] == ["You picked it"] * 2 and world.tg.downloads == 2
    world.movies[[m["title"] for m in world.movies].index("Known")].update(
        hasFile=True, movieFile={"size": 5, "quality": {"quality": {"name": "WEBDL-720p"}}})
    run(d, press(d))
    assert d.view()["attention"][0]["reason"] == "have" and world.tg.downloads == 2


def test_older_entries_are_found_by_file_name(world):
    d = world.drop()
    d.state.d["baseline"] = 10
    add(world, 5, "Known 2024.mkv")                                    # from before Telegarr's first message
    add(world, 6, "Known 2024.mkv", size=9)
    d.state.d["history"] = [{"title": "Known (2024)", "app": "Radarr", "kind": "radarr", "how": "Exact name",
                             "file": "Known 2024.mkv", "at": 1, "size": 5}]
    run(d, press(d))
    assert d.view()["history"][0]["msg"] == 5 and world.tg.downloads == 1


def test_a_restart_in_between(world):
    d = world.drop()
    d.state.d["baseline"] = 10
    add(world, 5, "Known 2024.mkv")
    d.state.d["history"] = [{"title": "Known (2024)", "app": "Radarr", "kind": "radarr", "how": "Exact name",
                             "file": "Known 2024.mkv", "at": 1}]
    d.pause(True)
    asyncio.run(press(d)())
    d = world.drop()                                                   # started again
    d.pause(False)
    run(d, d.catch_up)
    assert world.tg.downloads == 1 and d.view()["history"][0]["title"] == "Known (2024)" and d.state.d["again"] == []
    run(d, d.catch_up)
    assert world.tg.downloads == 1                                     # and only once


def test_refusals(world):
    d = cancelled(world)
    x = d.state.d["history"][0]

    def no(words, at=None):
        with pytest.raises(Refused, match=words):
            asyncio.run(d.redownload(at or x["at"], x["title"]))
    no("isn't in the history", at=5)
    d.queued.add(11)
    no("already in the queue")
    d.queued.clear()
    d.state.d["attention"]["11"] = {}
    no("waiting under Attention")
    d.state.d["attention"].clear()
    world.tg.messages.clear()
    no("wasn't found in your channel")
    x["channel"] = -5
    no("doesn't watch any more")
    assert d.queued == set() and d.state.d["again"] == []
