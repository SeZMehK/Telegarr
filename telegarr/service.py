"""The service: watch the channel, download, import, report back."""
import asyncio
import json
import logging
import shutil
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

from telethon import events, utils

from . import __version__
from .arr import KINDS, Arr, Ask, Attention, DownloadFailed, cause
from .config import INCOMING, MARKER, STATE, app_list, load_config, now_open, write_private
from .importing import import_video, listed
from .logs import Logs
from .matching import (MOVIE, check, describe, guess_title, name_key, norm, parse, pick_episodes, refuse_replacing,
                       show_name, size_text)
from .names import is_episode, strip_tags, target_name
from .posters import Posters, remote_poster
from .notify import Notifier
from .storage import CHUNK, delete_video, drop_parts, move_video, resume_at, storage_ready, tidy
from .telegram import NotReady, find_channel, make_client

ATTEMPTS = 3
CHECK_EVERY = 300                  # seconds between checks for missed messages
SPEED_WINDOW = 15                  # seconds the shown download speed is averaged over
WATCH_EVERY = 24 * 3600            # seconds between searches for a title that isn't listed yet
UNLISTED_EVERY = 6 * 3600          # and between looks for an episode that Sonarr doesn't list yet
PROGRESS = 32 * 1024**2            # a try that got this much further doesn't count as failed
HISTORY = 500                      # how many videos to remember, unless a person chooses otherwise
MOST = 5000                        # the page loads them all at once
LOOK_BACK = 3000                   # how many messages to go through for a video from an older version

log = logging.getLogger("telegarr")


class Job:
    """One forwarded video."""

    def __init__(self, mid, stem, ext, size, choice=None):
        self.id, self.stem, self.ext, self.size = mid, stem, ext, size or 0
        self.choice = choice                 # where it goes: {app, ids, label, how, replace, picked}
        self.watch = {}                      # {"watch":, "found":} of a video that is tried again
        self.kind = "sonarr" if is_episode(stem) else "radarr"
        self.task = None
        self.stage, self.got, self.cancelled = "queued", 0, False
        self.samples = deque()               # (time, bytes) of the last seconds

    def folder(self, base):
        return Path(base) / self.stem

    def target(self, base):
        return self.folder(base) / f"{self.stem}{self.ext}"

    def progress(self, got):
        """Note how far the download is. Going back to 0 starts a new try."""
        now = time.monotonic()
        if got < self.got or not self.samples:
            self.samples.clear()
        self.got = got
        if not self.samples or now - self.samples[-1][0] >= 0.5:
            self.samples.append((now, got))

    def speed(self):
        """Bytes per second lately, falling to 0 if nothing arrives. None until there's enough to tell."""
        now = time.monotonic()
        while len(self.samples) > 1 and now - self.samples[1][0] > SPEED_WINDOW:
            self.samples.popleft()
        if self.stage != "downloading" or not self.samples or now - self.samples[0][0] < 2:
            return None
        at, got = self.samples[0]
        return (self.got - got) / (now - at)

    def view(self, app=None):
        speed = self.speed()
        eta = (self.size - self.got) / speed if speed and speed >= 1024 and self.size else None
        return {"id": self.id, "name": self.stem + self.ext, "app": app or KINDS[self.kind],
                "label": (self.choice or {}).get("label") or "", "size": self.size,
                "stage": self.stage, "got": self.got, "speed": speed and round(speed), "eta": eta and round(eta)}


class State:
    """What Telegarr remembers between restarts."""

    def __init__(self):
        self.d = json.loads(STATE.read_text()) if STATE.exists() else {}
        self.d.setdefault("channel", None)
        self.d.setdefault("baseline", None)  # ignore messages up to this one
        self.d.setdefault("done", [])        # finished messages, so a restart never repeats one
        self.d.setdefault("status", {})      # message id -> id of our status message
        self.d.setdefault("attention", {})   # message id -> what needs a person
        self.d.setdefault("choices", {})     # message id -> what a person picked, until it is imported
        self.d.setdefault("history", [])     # newest first
        self.d.setdefault("keep", HISTORY)   # and how many of them
        self.d.setdefault("names", {})       # show name in file names -> the show a person picked for it
        self.d.setdefault("paused", False)
        self.d.setdefault("front", [])       # videos moved to the top of the queue, first one first
        self.d.setdefault("again", [])       # videos asked for again: their messages can be older than the rest
        self.d.setdefault("folders", [])     # folders we made for a video, to remove once they are empty
        self.d.setdefault("now", [])         # videos that don't wait for the download hours
        if "totals" not in self.d:           # sizes are only known from now on
            kinds = [x.get("kind", x["app"].lower()) for x in self.d["history"]]
            self.d["totals"] = {"radarr": kinds.count("radarr"), "sonarr": kinds.count("sonarr"), "bytes": 0,
                                "since": time.time() if kinds else None}
        for a in self.d["attention"].values():       # from 0.10 or older
            if a.get("single") and "unlisted" not in a:
                a["unlisted"] = "doesn't list that episode" in a["why"]
        for a in self.d["attention"].values():       # from 0.5.0 or older
            if "kind" not in a:
                a.update(app=a["app"].lower(), kind=a["app"].lower(), reason="unclear")
        for x in self.d["history"]:
            x.setdefault("kind", x["app"].lower())

    def use_channel(self, channel_id, latest):
        """Message numbers only mean something within one channel, so a new channel starts fresh."""
        if self.d["channel"] not in (None, channel_id):
            self.d.update(baseline=None, done=[], status={}, attention={}, choices={}, front=[], now=[], again=[])
        self.d["channel"] = channel_id
        if self.d["baseline"] is None:
            self.d["baseline"] = latest
        self.save()

    def save(self):
        self.d["done"] = sorted(set(self.d["done"]))[-2000:]
        self.d["history"] = self.d["history"][:self.d["keep"]]
        write_private(STATE, self.d)

    def finish(self, mid):
        self.d["done"].append(mid)
        self.d["choices"].pop(str(mid), None)
        for k in ("front", "now", "again"):
            self.d[k] = [i for i in self.d[k] if i != mid]
        if str(mid) not in self.d["attention"]:      # otherwise its message will be updated later
            self.d["status"].pop(str(mid), None)
        self.save()


def title_of(ids):
    """The movie or show in {"movie": 1} or {"show": 1, "episodes": [2]}."""
    return ids.get("movie") or ids.get("show")


def likely_title(stem):
    """What to call a video that was never matched: "Some Show S01E02" or "Some Movie (2024)"."""
    name = strip_tags(stem)
    ep, movie = re.search(r"(?i)(?<![a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,4})(?!\d)", name), MOVIE.search(name)
    if ep:
        return f"{guess_title(stem)} S{int(ep[1]):02}E{int(ep[2]):02}"
    if is_episode(stem):
        return stem
    return guess_title(stem) + (f" ({movie['y']})" if movie else "")


def poster_of(a):
    """Whose poster goes with a waiting video, or None if we don't know what it is."""
    m = a.get("match") or next(iter(a.get("options") or []), None)
    if m:
        return {"app": m["app"], "id": title_of(m["ids"])}
    if a.get("show"):
        return {"app": a["app"], "id": a["show"]}
    f = a.get("found")
    if f and (f.get("in_library") or f.get("poster")):
        return {"app": f["app"], "id": f["in_library"]} if f["in_library"] else {"app": f["app"], "new": f["key"]}
    return None


def group_of(a):
    """Waiting episodes of one show that need the same answer share a group. None = on its own."""
    if a["kind"] != "sonarr" or a["reason"] not in ("missing", "where", "unclear"):
        return None
    key = name_key(a["stem"])
    return key and "/".join(["number" if a.get("single") else a["reason"], key, *(f"{o['app']}:{o['ids'].get('show')}" for o in a.get("options") or [])])


class Refused(Exception):
    """Something asked for in the web UI can't be done. The text is shown to the person."""


class Drop:
    def __init__(self, client, channel, apps, min_free_gb=20, notifier=None, hours=None):
        self.client, self.channel = client, channel
        self.apps = apps                                      # every Radarr and Sonarr, as a list
        self.min_free = min_free_gb * 1024**3
        self.hours = hours or {}                              # {on, from, to}: when downloads may start
        self.posters = Posters()
        self.state = State()
        self.checking, self.pending, self.queued, self.wake = [], [], set(), asyncio.Event()
        self.asking = asyncio.Lock()                          # one library check at a time
        self.going = asyncio.Event()                          # cleared while paused
        if not self.state.d["paused"]:
            self.going.set()
        self.active = None
        self.busy, self.background = set(), set()
        self.notifier = notifier or Notifier({})

    def app(self, app_id):
        app = next((a for a in self.apps if a.id == app_id), None)
        if not app:
            raise Attention("The Radarr or Sonarr it was for is no longer set up.")
        return app

    def picture(self, of, found=None):
        """The poster for an alert: a function that finds its public address later, away from the queue.
        None = no poster."""
        app = of and next((a for a in self.apps if a.id == of["app"]), None)
        if not app:
            return None

        def find():
            try:
                kind = "movie" if app.kind == "radarr" else "series"
                return remote_poster(app.call("GET", f"{kind}/{of['id']}", timeout=20)) if of.get("id") else found["poster"]
            except (OSError, ValueError) as e:
                log.info("No poster for an alert: %s", e)
                return None
        return find

    async def say(self, mid, text):
        """Post or update the one status message for this video."""
        key = str(mid)
        try:
            sid = self.state.d["status"].get(key)
            if sid:
                await self.client.edit_message(self.channel, sid, text, parse_mode=None)
            else:
                sent = await self.client.send_message(self.channel, text, reply_to=mid, parse_mode=None)
                self.state.d["status"][key] = sent.id
                self.state.save()
        except Exception as e:
            log.warning("Couldn't post status: %s", e)

    async def enqueue(self, msg):
        if (msg.id <= self.state.d["baseline"] and msg.id not in self.state.d["again"] or msg.id in self.state.d["done"]
                or msg.id in self.queued):
            return
        name = target_name(msg)
        if name:
            await self.add(Job(msg.id, *name, msg.file.size, self.state.d["choices"].get(str(msg.id))))

    async def add(self, job):
        self.queued.add(job.id)
        log.info("Queued: %s%s", job.stem, job.ext)
        if job.choice:                               # a person already decided
            self.line_up(job)
        else:
            job.stage = "checking"
            self.checking.append(job)
            job.task = asyncio.ensure_future(self.check(job))
        await self.say(job.id, f"Queued: {job.stem}")

    def line_up(self, job):
        job.stage = "queued"
        self.pending.append(job)
        self.sort()
        self.wake.set()

    def sort(self):
        front = self.state.d["front"]
        self.pending.sort(key=lambda j: front.index(j.id) if j.id in front else len(front))

    async def check(self, job):
        """Before downloading: do we know what it is, and is there no file for it yet?"""
        try:
            async with self.guarding(job):
                try:
                    await self.identify(job)
                except (OSError, ValueError) as e:
                    if len([a for a in self.apps if a.kind == job.kind]) != 1:
                        raise Attention(f"Couldn't check your libraries ({cause(e)}). Try again when they're all running.") from e
                    # Only one place it can go, so download now and match it afterwards
                    log.warning("Couldn't check the library for %s, downloading first", job.stem)
                job.task = None
                self.checking.remove(job)
                self.line_up(job)
        finally:
            if job in self.checking:
                self.checking.remove(job)

    async def identify(self, job):
        """Work out where it goes. Raises Ask when a person has to decide."""
        for attempt in range(1, ATTEMPTS + 1):
            try:
                async with self.asking:
                    match = await asyncio.to_thread(check, list(self.apps), job.stem, job.size, dict(self.state.d["names"]))
                break
            except (OSError, ValueError) as e:       # includes connection and HTTP errors
                log.warning("Library check failed (%d): %s", attempt, e)
                if attempt == ATTEMPTS:
                    raise
                await asyncio.sleep(20 * attempt)
        log.debug("%s is %s in %s (%s)", job.stem, match.label, match.app.name, match.how)
        job.choice = {"app": match.app.id, "ids": match.ids, "label": match.label, "how": match.how}

    @asynccontextmanager
    async def guarding(self, job):
        """Whatever goes wrong with one video ends up in front of a person, and never stops the rest."""
        try:
            yield
            return
        except asyncio.CancelledError:
            if not job.cancelled:
                raise                                # Telegarr itself is stopping
            log.info("Cancelled: %s", job.stem)
            self.note(job, "cancelled")
            await self.say(job.id, f"Cancelled: {job.stem}")
        except Attention as e:
            await self.needs_attention(job, e)
        except Exception as e:
            log.exception("Unexpected error on %s", job.stem)
            await self.needs_attention(job, f"Unexpected error: {e}")
        self.close(job)

    def close(self, job):
        self.state.finish(job.id)
        self.queued.discard(job.id)

    async def catch_up(self):
        msgs = await self.client.get_messages(self.channel, limit=500, min_id=self.state.d["baseline"])
        for m in reversed(msgs):
            await self.enqueue(m)
        older = [i for i in self.state.d["again"] if i not in self.queued and str(i) not in self.state.d["attention"]]
        for mid, m in zip(older, await self.client.get_messages(self.channel, ids=older) if older else []):
            if m and m.media:
                await self.enqueue(m)
            else:                                    # deleted meanwhile
                self.state.finish(mid)

    async def poll(self):
        while True:
            await asyncio.sleep(CHECK_EVERY)
            try:
                await self.catch_up()
            except Exception as e:
                log.warning("Check for missed messages failed: %s", e)

    async def wait_for_storage(self, base, job):
        told = False
        while not await asyncio.to_thread(storage_ready, base):
            if not told:
                job.stage = "waiting"
                log.warning("%s is not available (no %s file), waiting", base, MARKER)
                await self.say(job.id, f"Waiting for the storage: {job.stem}")
                told = True
            await asyncio.sleep(60)

    async def fetch(self, base, job, target):
        """Download to .incoming, then move into place. Returns False if the message is gone."""
        attempt = 1
        while attempt <= ATTEMPTS:
            await self.wait_for_storage(base, job)
            await self.going.wait()
            job.stage = "downloading"
            part, start = None, 0
            try:
                # Fetch the message again: file references expire while waiting in the queue
                fresh = await self.client.get_messages(self.channel, ids=job.id)
                if not fresh or not fresh.media:
                    return False
                part = base / INCOMING / f"{job.id}-{getattr(fresh.document, 'id', 0)}.part"
                part.parent.mkdir(exist_ok=True)
                start = resume_at(part, job.size)
                if shutil.disk_usage(base).free < job.size - start + self.min_free:
                    raise DownloadFailed("Not enough free space. Clear some, then forward it again.")
                job.got = start
                job.samples.clear()
                job.progress(start)
                gb = job.size / 1024**3
                where = f" from {start * 100 // job.size}%" if start else ""
                log.info("Downloading %s%s (%.2f GB)%s, attempt %d", job.stem, job.ext, gb, where, attempt)
                await self.say(job.id, f"Downloading ({gb:.2f} GB){where}: {job.stem}")
                last = time.monotonic()

                async def progress(got, total):
                    nonlocal last
                    job.progress(got)
                    if not self.going.is_set() and got != total:
                        # Telegram sends nothing more until this returns
                        await self.say(job.id, f"Paused at {got * 100 // (total or got)}%: {job.stem}")
                        await self.going.wait()
                        job.samples.clear()
                    if total and time.monotonic() - last > 60:
                        last = time.monotonic()
                        await self.say(job.id, f"Downloading {got * 100 // total}% of {gb:.2f} GB: {job.stem}")

                if start:
                    await self.go_on(fresh, part, start, job.size, progress)
                else:
                    with part.open("wb") as f:
                        await self.client.download_media(fresh, file=f, progress_callback=progress)
                got = part.stat().st_size
                if job.size and got != job.size:
                    raise IOError(f"incomplete: {got} of {job.size} bytes")
                target.parent.mkdir(exist_ok=True)
                part.rename(target)
                return True
            except asyncio.CancelledError:
                if job.cancelled and part:           # otherwise Telegarr is stopping, and goes on from here next time
                    part.unlink(missing_ok=True)
                raise
            except Attention:
                raise
            except Exception as e:
                log.warning("Attempt %d failed for %s: %s", attempt, job.stem, e)
                attempt = 1 if job.got - start >= PROGRESS else attempt + 1
                try:
                    # Going on failed twice, and not for lack of a connection: the last try is from the start
                    stuck = start and job.got <= start and attempt == ATTEMPTS and not isinstance(
                        e, (ConnectionError, TimeoutError, EOFError))
                    if part and (stuck or not resume_at(part, job.size)):
                        part.unlink(missing_ok=True)
                except OSError:
                    pass
                if attempt <= ATTEMPTS:
                    await asyncio.sleep(20 * attempt)
        raise DownloadFailed(f"Download failed after {ATTEMPTS} tries. Try again, or forward it again.")

    async def go_on(self, message, part, start, size, progress):
        """The rest of a file, from a whole piece on."""
        with part.open("r+b") as f:
            f.truncate(start)
            f.seek(start)
            # limit is only there to be big enough. As a divisor of the offset it also makes Telethon ask for
            # plain pieces, exactly as it does for a whole file
            stream = self.client.iter_download(message.media, offset=start, limit=start, request_size=CHUNK, file_size=size)
            got = start
            try:
                while got < size:
                    piece = await anext(stream, None)
                    if not piece:
                        break
                    f.write(piece)
                    got += len(piece)
                    await progress(got, size)
            finally:
                await stream.close()

    async def handle(self, job):
        if job.choice:
            app = self.app(job.choice["app"])
            if not job.choice.get("replace"):        # it may have got a file while this one waited
                try:
                    match = await asyncio.to_thread(describe, app, job.choice["ids"])
                    refuse_replacing(match, size_text(job.size))
                except (OSError, ValueError) as e:
                    log.warning("Couldn't check %s again: %s", app.name, e)
        else:
            app = next((a for a in self.apps if a.kind == job.kind), None)
            if not app:
                raise Attention(f"{KINDS[job.kind]} isn't set up.")
        if not await self.place(job, app):
            log.warning("Message was deleted, dropping %s", job.stem)
            return
        if not job.choice:
            job.stage = "importing"
            try:
                await self.identify(job)
            except (OSError, ValueError) as e:
                raise Attention(self.no_answer(app, e)) from e
            app = self.app(job.choice["app"])
            await self.place(job, app)
        job.stage = "importing"                      # from here on it can't be cancelled
        await self.say(job.id, f"Importing into {app.name}: {job.stem}")
        await self.bring_in(job, app)

    @staticmethod
    def no_answer(app, e):
        return (f"{app.name} didn't answer properly ({e}). The file is safe. "
                "Try again, or forward the video again; it won't download twice.")

    async def place(self, job, app):
        """Get the video into this app's download folder. Returns False if the message is gone."""
        base = Path(app.local_dir)
        target = job.target(base)
        await self.wait_for_storage(base, job)
        if job.stem not in self.state.d["folders"] and (target.exists() or not target.parent.exists()):
            self.state.d["folders"].append(job.stem)
            self.state.save()
        if target.exists():
            # Left from an earlier try: just import it
            if target.stat().st_size != job.size:
                raise Attention("A different file with this name is already waiting. "
                                "Import or delete that one first.")
            log.info("Already downloaded, importing: %s", job.stem)
            return True
        for other in self.apps:                      # downloaded earlier, for another app
            found = job.target(other.local_dir)
            if other is not app and storage_ready(other.local_dir) and found.exists() and found.stat().st_size == job.size:
                log.info("Moving %s to the folder for %s", job.stem, app.name)
                job.stage = "importing"
                await asyncio.to_thread(move_video, found, base, target)
                return True
        return await self.fetch(base, job, target)

    async def bring_in(self, job, app):
        c, target = job.choice, job.target(app.local_dir)
        for attempt in range(1, ATTEMPTS + 1):
            try:
                label = await asyncio.to_thread(import_video, app, job.folder(app.local_dir), c["ids"], c["how"],
                                                c.get("replace") is True, c.get("picked") is True)
                break
            except (OSError, ValueError) as e:       # includes connection and HTTP errors
                log.warning("%s request failed (%d): %s", app.name, attempt, e)
                if attempt == ATTEMPTS:
                    raise Attention(self.no_answer(app, e)) from e
                await asyncio.sleep(30 * attempt)
            if storage_ready(app.local_dir) and not target.exists():
                label = c["label"]                   # it did import, only the answer got lost
                break
        await self.imported(job, app, label, c["how"])
        await self.tidy_up([n for n in self.state.d["folders"] if n == job.stem], 0)      # the video is gone from it

    def record(self, job, title, app, kind, how, **more):
        """One more line in the history. msg and channel are where the video can be found again."""
        self.state.d["history"].insert(0, {
            "title": title, "app": app.name if app else KINDS[kind], "kind": kind, "how": how, "app_id": app.id if app else None,
            "title_id": title_of(job.choice["ids"]) if job.choice else None, "file": job.stem + job.ext, "at": time.time(),
            "size": job.size, "msg": job.id, "channel": self.state.d["channel"], **more})

    def note(self, job, result, title=None, app_id=None, kind=None):
        """A video that a person took off the queue or the list."""
        c = job.choice or {}
        app = next((a for a in self.apps if a.id == (c.get("app") or app_id)), None)
        kind = app.kind if app else kind or job.kind
        app = app or next((a for a in self.apps if a.kind == kind), None)
        self.record(job, title or c.get("label") or likely_title(job.stem), app, kind, result.capitalize(), result=result,
                    **({"ids": c["ids"]} if c.get("picked") else {}))
        self.state.save()

    async def imported(self, job, app, label, how):
        log.info("Imported [%s]: %s", app.name, label)
        c = job.choice
        self.record(job, label, app, app.kind, how, **({"ids": c["ids"]} if c.get("picked") else {}))
        self.state.d["totals"][app.kind] += 1
        self.state.d["totals"]["bytes"] += job.size
        # Earlier tries with the same file are settled too
        self.state.d["attention"] = {k: a for k, a in self.state.d["attention"].items()
                                     if (a["stem"], a["ext"]) != (job.stem, job.ext)}
        self.state.save()
        note = "" if how == "Exact name" else f" ({how[0].lower()}{how[1:]})"
        await self.say(job.id, f"Imported: {label}{note}")
        self.notifier.event("imported", "Imported", label, how, app.name,
                            self.picture({"app": app.id, "id": title_of(job.choice["ids"])}), f"Imported: {label}")

    def downloaded(self, stem, ext, size):
        """Is the video already in one of our folders, from an earlier try?"""
        job = Job(0, stem, ext, size)
        for app in self.apps:
            try:
                if job.target(app.local_dir).stat().st_size == job.size:
                    return True
            except OSError:
                pass
        return False

    async def needs_attention(self, job, why):
        log.log(logging.ERROR if isinstance(why, DownloadFailed) else logging.WARNING, "Needs attention: %s - %s", job.stem, why)
        failed = isinstance(why, DownloadFailed)
        ask = why if isinstance(why, Ask) else None
        data = dict(ask.data) if ask else {}
        app_id = (data.get("match") or {}).get("app") or data.pop("app", None) or (job.choice or {}).get("app")
        app = next((a for a in self.apps if a.id == app_id), None)
        kind = app.kind if app else data.get("kind", job.kind)
        have = await asyncio.to_thread(self.downloaded, job.stem, job.ext, job.size)
        self.state.d["attention"][str(job.id)] = entry = {
            **data, "stem": job.stem, "ext": job.ext, "size": job.size, "app": app_id, "kind": kind, "why": str(why),
            "reason": ask.reason if ask else "failed" if failed else "unclear", "downloaded": have, "at": time.time()}
        group = group_of(entry)
        others = [a for k, a in self.state.d["attention"].items() if group and k != str(job.id) and group_of(a) == group]
        if entry["reason"] == "missing":             # a search for the title goes on for later episodes too
            for a in (job.watch, *others):
                entry.update({k: a[k] for k in ("watch", "found") if a.get(k)})
        self.state.save()
        await self.say(job.id, f"Needs attention: {job.stem}\n{why}")
        if any(time.time() - a["at"] < 24 * 3600 for a in others):
            return                                   # one alert for the show is enough
        about = guess_title(job.stem)
        short = str(why) if about.lower() in str(why).lower() else f"{about}: {why}"
        title = "Download failed" if failed else {"have": "You already have this", "missing": "Not in your library",
                                                  "where": "Where should this go?"}.get(ask and ask.reason, "Needs attention")
        self.notifier.event("failed" if failed else "attention", title, job.stem + job.ext, str(why),
                            app.name if app else KINDS[kind], self.picture(poster_of(entry), entry.get("found")), short)

    async def worker(self):
        while True:
            while not (job := self.next_up()):
                self.wake.clear()
                try:
                    await asyncio.wait_for(self.wake.wait(), 20)      # the download hours may begin meanwhile
                except TimeoutError:
                    pass
            self.active = job
            self.pending.remove(job)
            job.task = asyncio.ensure_future(self.handle(job))
            try:
                async with self.guarding(job):
                    await job.task
                    self.close(job)
            finally:
                self.active = None
            await self.clean_up()

    async def clean_up(self):
        """After each video: empty folders we made, and unfinished downloads that nothing needs any more."""
        await self.tidy_up(self.state.d["folders"])
        await asyncio.to_thread(drop_parts, [a.local_dir for a in self.apps],
                                self.queued | {int(k) for k in self.state.d["attention"]})

    async def tidy_up(self, names, age=1800):
        settled = await asyncio.to_thread(tidy, [a.local_dir for a in self.apps], list(names), age) if names else []
        if self.active and age and self.active.stem in settled:
            settled.remove(self.active.stem)         # a video began meanwhile, and its folder is still to come
        if settled:
            self.state.d["folders"] = [n for n in self.state.d["folders"] if n not in settled]
            self.state.save()

    async def tidy_idle(self):
        """Also between videos. Not while there's one: its folder may be about to be made."""
        if not self.active:
            await self.tidy_up(self.state.d["folders"])

    def held(self):
        """Why no download may start right now: "paused", "hours" or None."""
        if not self.going.is_set():
            return "paused"
        return None if now_open(self.hours, time.strftime("%H:%M")) else "hours"

    def next_up(self):
        held = self.held()
        if held == "hours":
            return next((j for j in self.pending if j.id in self.state.d["now"]), None)
        return self.pending[0] if self.pending and not held else None

    # ------------------------------------------------ titles that aren't listed yet

    def fill_history(self):
        """Imports from before 0.9.0 didn't note which title it was. Look it up by name, for the posters."""
        for app in self.apps:
            old = [x for x in self.state.d["history"] if "title_id" not in x and x["app"] == app.name]
            if not old:
                continue
            if app.kind == "radarr":
                known = {f"{m['title']} ({m['year']})": m["id"] for m in app.library()}
            else:
                known = {s["title"]: s["id"] for s in app.library()}
            for x in old:
                name = x["title"] if app.kind == "radarr" else re.sub(r" S\d+E\d+.*$", "", x["title"])
                if name in known:
                    x.update(app_id=app.id, title_id=known[name])

    async def watcher(self):
        try:
            await asyncio.to_thread(self.fill_history)
            self.state.save()
        except Exception as e:
            log.warning("Couldn't look up older imports: %s", e)
        while True:
            await asyncio.sleep(600)
            try:
                await self.tidy_idle()
                await self.look_for_titles()
                await self.look_for_episodes()
            except Exception:
                log.exception("Looking for new titles failed")

    async def look_for_titles(self):
        """Search again for the titles a person asked us to keep an eye on. Never adds anything."""
        due = {}
        for k, a in self.state.d["attention"].items():
            w = a.get("watch")
            if w and w["next"] <= time.time():
                due.setdefault((w["app"], w["q"], w.get("year")), []).append(k)
        for (app_id, q, year), keys in due.items():
            app = next((a for a in self.apps if a.id == app_id), None)
            found, wait = None, WATCH_EVERY
            try:
                app and app.forget()
                found = app and await asyncio.to_thread(listed, app, q, year)
            except (OSError, ValueError) as e:
                log.warning("Couldn't search %s for %s: %s", app.name, q, e)
                wait = 3600
            waiting = [a for a in (self.state.d["attention"].get(k) for k in keys) if a and a.get("watch")]
            for a in waiting:
                if found:
                    del a["watch"]
                    a["found"] = {**found, "app": app_id}
                else:
                    a["watch"].update(next=time.time() + wait, **({} if wait == 3600 else {"last": time.time()}))
            self.state.save()
            if found and waiting:
                title = found["title"] + (f" ({found['year']})" if found["year"] else "")
                log.info("%s can be found now", title)
                where = f"is in {app.name} now. Try again to import it." if found["in_library"] else f"can be added to {app.name} now."
                self.notifier.event("attention", "Found it", title, f"{title} {where}", app.name,
                                    self.picture(poster_of({"found": {**found, "app": app_id}}), found))

    async def look_for_episodes(self):
        """Episodes of new shows often get listed days later. Look again now and then, and go on once one is there."""
        due = [int(k) for k, a in self.state.d["attention"].items()
               if a.get("unlisted") and a.get("next", a["at"] + UNLISTED_EVERY) <= time.time()]
        if due:
            for app in self.apps:
                app.forget()
        for mid in due:
            a = self.state.d["attention"].get(str(mid))
            if not a or mid in self.busy or mid in self.queued:
                continue
            wait, there = UNLISTED_EVERY, True
            try:
                async with self.asking:
                    await asyncio.to_thread(check, list(self.apps), a["stem"], a["size"], dict(self.state.d["names"]))
            except Ask as e:
                there = not e.data.get("unlisted")   # any other question is news, so ask that one
            except (OSError, ValueError) as e:
                log.info("Couldn't look for %s again: %s", a["stem"], e)
                wait, there = 3600, False
            if self.state.d["attention"].get(str(mid)) is not a or mid in self.busy:
                continue                             # a person was faster
            if there:
                log.info("Listed now: %s", a["stem"])
                await self.retry(mid)
            else:
                a.update(next=time.time() + wait, **({"looked": time.time()} if wait == UNLISTED_EVERY else {}))
                self.state.save()

    async def watch(self, mids, app_id, q):
        """Search once now, then once a day. Returns the title if it is there already."""
        entries = [self.entry(m) for m in mids]
        app, q = self.app(app_id), " ".join(str(q).split())[:200]
        if not q or any(a["reason"] != "missing" for a in entries):
            raise Refused("There's nothing to look for.")
        mt = MOVIE.search(strip_tags(entries[0]["stem"])) if app.kind == "radarr" else None
        year = int(mt["y"]) if mt else None
        found = await asyncio.to_thread(listed, app, q, year)
        for a in entries:
            a.pop("watch", None)
            a.pop("found", None)
            if found:
                a["found"] = {**found, "app": app.id}
            else:
                a["watch"] = {"app": app.id, "q": q, "year": year, "last": time.time(), "next": time.time() + WATCH_EVERY}
        self.state.save()
        return found

    def not_found(self, mids):
        """It turned out that it can't be added yet, so offer to keep checking again."""
        for m in mids:
            self.entry(m).pop("found", None)
        self.state.save()

    def unwatch(self, mids):
        for m in mids:
            self.entry(m).pop("watch", None)
        self.state.save()

    # ------------------------------------------------ asked for in the web UI

    def pause(self, on):
        self.state.d["paused"] = on
        self.state.save()
        self.going.clear() if on else self.going.set()
        self.wake.set()
        log.info("Downloads paused" if on else "Downloads resumed")

    def move_up(self, mid, now=False):
        """To the top of the queue. now: also outside the download hours."""
        if not any(j.id == mid for j in self.pending + self.checking):
            raise Refused("That video isn't in the queue any more.")
        d = self.state.d
        d["front"] = [mid, *(i for i in d["front"] if i != mid)]
        if now and mid not in d["now"]:
            d["now"].append(mid)
        self.state.save()
        self.sort()
        self.wake.set()

    def remember(self, stem, app, show, title):
        """From now on, episodes with this show name go to this show."""
        key = name_key(stem)
        if key:
            self.state.d["names"][key] = {"name": show_name(stem)[0], "app": app.id, "show": show, "title": title,
                                          "at": time.time()}
            log.info("Remembered: %s is %s", show_name(stem)[0], title)

    def keep(self, count):
        """How many videos the history holds. The oldest ones above that are gone right away. Returns how many."""
        if type(count) is not int or not 1 <= count <= MOST:
            raise Refused(f"Enter a whole number from 1 to {MOST:,}.")
        before = len(self.state.d["history"])
        self.state.d["keep"] = count
        self.state.save()
        gone = before - len(self.state.d["history"])
        log.info("The history keeps %d videos now%s", count, f", so the oldest {gone} were removed from it" if gone else "")
        return gone

    def forget_name(self, key):
        if not self.state.d["names"].pop(key, None):
            raise Refused("That name is already forgotten.")
        self.state.save()

    async def use_show(self, mids, app_id, show):
        """Every one of these waiting episodes belongs to this show. Each finds its own episode."""
        entries = [self.entry(m) for m in mids]
        app = self.app(app_id)
        if app.kind != "sonarr" or not entries:
            raise Refused("Pick a show.")
        s = await asyncio.to_thread(app.call, "GET", f"series/{int(show)}")
        for a in entries:
            key = name_key(a["stem"])
            if not key:
                raise Refused("These names have no show in them. Choose the episodes one by one.")
            if a["reason"] == "missing" and key == norm(s["title"]):
                self.state.d["names"].pop(key, None)         # found by its own name from now on
            else:
                self.remember(a["stem"], app, s["id"], s["title"])
        for m in mids:
            if str(m) in self.state.d["attention"] and m not in self.queued:
                await self.retry(m)
        return s["title"]

    async def cancel(self, mid):
        for job in self.pending:
            if job.id == mid:
                self.pending.remove(job)
                log.info("Removed from the queue: %s", job.stem)
                self.note(job, "cancelled")
                await self.say(mid, f"Cancelled: {job.stem}")
                self.state.finish(mid)
                self.queued.discard(mid)
                return
        job = next((j for j in self.checking if j.id == mid), self.active)
        if not job or job.id != mid:
            raise Refused("That video isn't in the queue any more.")
        if job.stage == "importing":
            raise Refused("It's already being imported, so it can't be cancelled.")
        job.cancelled = True
        job.task.cancel()

    def entry(self, mid):
        a = self.state.d["attention"].get(str(mid))
        if not a:
            raise Refused("That video is no longer waiting.")
        if mid in self.busy:
            raise Refused("It's already being imported.")
        if mid in self.queued:
            raise Refused("It's already in the queue.")
        return a

    def again(self, mid):
        """Take it out of the list of waiting videos, back to the queue."""
        del self.state.d["attention"][str(mid)]
        self.state.d["done"] = [i for i in self.state.d["done"] if i != mid]
        self.state.d["again"].append(mid)
        self.state.save()

    async def retry(self, mid):
        a = self.entry(mid)
        self.again(mid)
        for app in self.apps:
            app.forget()                             # it may have been added a moment ago
        job = Job(mid, a["stem"], a["ext"], a["size"])
        job.watch = {k: a[k] for k in ("watch", "found") if a.get(k)}
        await self.add(job)

    async def dismiss(self, mid, delete=False):
        """Take it off the list. delete: and the downloaded file with it. Returns whether a file was deleted."""
        a = self.entry(mid)
        gone, bases = False, [app.local_dir for app in self.apps]
        if delete:
            job = Job(0, a["stem"], a["ext"], a["size"])
            for base in bases:
                gone = await asyncio.to_thread(delete_video, base, job.target(base), a["size"]) or gone
            if gone:
                log.info("Deleted: %s%s", a["stem"], a["ext"])
                for x in self.state.d["attention"].values():
                    if (x["stem"], x["ext"], x["size"]) == (a["stem"], a["ext"], a["size"]):
                        x["downloaded"] = False
        await asyncio.to_thread(drop_parts, bases, None, mid)
        self.state.d["attention"].pop(str(mid), None)
        self.state.d["status"].pop(str(mid), None)
        self.state.save()
        log.info("Dismissed: %s", a["stem"])
        self.note(Job(mid, a["stem"], a["ext"], a["size"]), "dismissed", (a.get("match") or {}).get("label"), a["app"], a["kind"])
        return gone

    async def redownload(self, at, title):
        """Something from the history once more, as if it was forwarded again. So it never replaces a file by itself."""
        x = next((x for x in self.state.d["history"] if x["at"] == at and x["title"] == title), None)
        if not x:
            raise Refused("That isn't in the history any more.")
        if x.get("channel") not in (None, self.state.d["channel"]):
            raise Refused("It came from a channel that Telegarr doesn't watch any more. Forward the video to your channel instead.")
        msg = await self.message_of(x)
        name = msg and target_name(msg)
        if not name:
            raise Refused("The video wasn't found in your channel, so it can't be downloaded again. Forward it once more.")
        mid = msg.id
        if mid in self.queued:
            raise Refused("It's already in the queue.")
        if str(mid) in self.state.d["attention"] or mid in self.busy:
            raise Refused("It's already waiting under Attention.")
        for app in self.apps:
            app.forget()                             # its file may have been deleted a moment ago
        job, app = Job(mid, *name, msg.file.size), next((a for a in self.apps if a.id == x.get("app_id")), None)
        self.queued.add(mid)                         # a second press finds it there
        self.state.d["done"] = [i for i in self.state.d["done"] if i != mid]
        self.state.d["again"].append(mid)            # still known after a restart
        self.state.save()
        log.info("Asked for again: %s", job.stem)
        if x.get("ids") and app:                     # a person picked the title, so its name alone isn't enough
            try:
                match = await asyncio.to_thread(describe, app, x["ids"])
                refuse_replacing(match, size_text(job.size))
                job.choice = {"app": app.id, "ids": match.ids, "label": match.label, "how": "You picked it", "picked": True}
                self.state.d["choices"][str(mid)] = job.choice
                self.state.save()
            except Ask as e:
                await self.needs_attention(job, e)
                return self.close(job)
            except (OSError, ValueError, Attention) as e:
                log.info("Couldn't use the title from last time: %s", e)
        await self.add(job)

    async def message_of(self, x):
        if x.get("msg"):
            msg = await self.client.get_messages(self.channel, ids=x["msg"])
            return msg if msg and msg.media else None
        # Before 0.12.0 the message wasn't noted. The newest one with that file name is it
        async for msg in self.client.iter_messages(self.channel, limit=LOOK_BACK):
            name = target_name(msg)
            if name and "".join(name) == x["file"] and x.get("size") in (None, msg.file.size):
                return msg
        return None

    async def pick(self, mid, app_id, ids, replace=False):
        """Take a waiting video as what the person chose. Raises Ask unless they agreed to replace a file."""
        a = self.entry(mid)
        self.busy.add(mid)
        try:
            app = self.app(app_id)
            match = await asyncio.to_thread(describe, app, ids)
            if not replace:
                refuse_replacing(match, size_text(a["size"]))
            here = await asyncio.to_thread(self.downloaded, a["stem"], a["ext"], a["size"])
            if app.kind == "sonarr" and a["reason"] in ("missing", "where", "unclear"):
                await self.learn(a, app, match)
        except BaseException:
            self.busy.discard(mid)
            raise
        choice = {"app": app.id, "ids": match.ids, "label": match.label, "how": "You picked it",
                  "picked": True, "replace": replace is True}
        job = Job(mid, a["stem"], a["ext"], a["size"], choice)
        if here:                                     # no need to wait for the queue
            t = asyncio.ensure_future(self.finish_pick(job, app))
            self.background.add(t)
            t.add_done_callback(self.background.discard)
            return match.label, False
        self.busy.discard(mid)
        self.state.d["choices"][str(mid)] = choice   # still known after a restart
        self.again(mid)
        await self.add(job)
        return match.label, True

    async def learn(self, a, app, match):
        """Remember what a person picked, but only if the file name's own numbers point at the same episode.
        Otherwise the show is numbered differently here, and later episodes would end up wrong."""
        try:
            show = match.ids["show"]
            s = await asyncio.to_thread(app.call, "GET", f"series/{show}")
            eps = await asyncio.to_thread(app.call, "GET", f"episode?seriesId={show}")
            read = (await asyncio.to_thread(parse, app, a["stem"])).get("parsedEpisodeInfo")
        except (OSError, ValueError):
            return
        same = sorted(e["id"] for e in pick_episodes(eps, read)) == sorted(match.ids["episodes"])
        if same and (a["reason"] != "missing" or name_key(a["stem"]) != norm(s["title"])):
            self.remember(a["stem"], app, show, s["title"])

    async def finish_pick(self, job, app):
        try:
            async with self.guarding(job):
                try:
                    if not await self.place(job, app):
                        raise Attention("The video is gone, both here and in Telegram.")
                except OSError as e:
                    raise Attention(f"Couldn't move the file: {e}") from e
                await self.bring_in(job, app)
                self.close(job)
        finally:
            self.busy.discard(job.id)

    def view(self):
        names = {a.id: a.name for a in self.apps}

        def show(job):
            c = job.choice
            return {**job.view(names.get((c or {}).get("app"))),
                    "poster": {"app": c["app"], "id": title_of(c["ids"])} if c else None}
        waiting = [{"id": int(k), "name": a["stem"] + a["ext"], "app": a["app"] if a["app"] in names else None,
                    "kind": a["kind"], "why": a["why"], "reason": a["reason"], "match": a.get("match"),
                    "options": a.get("options"), "new": a.get("new") or size_text(a["size"] or 0),
                    "downloaded": a["downloaded"], "at": a["at"], "busy": int(k) in self.busy,
                    "guess": guess_title(a["stem"]), "group": group_of(a),
                    "watch": a.get("watch"), "found": a.get("found"), "poster": poster_of(a),
                    "unlisted": bool(a.get("unlisted")), "looked": a.get("looked")}
                   for k, a in self.state.d["attention"].items()]
        return {"active": show(self.active) if self.active else None,
                "queue": [{**show(j), "now": j.id in self.state.d["now"]} for j in self.pending + self.checking],
                "held": self.held(), "hours": self.hours if self.hours.get("on") else None,
                "attention": sorted(waiting, key=lambda a: -a["at"]),
                "history": self.state.d["history"], "keep": self.state.d["keep"], "totals": self.state.d["totals"]}


def make_apps(cfg):
    return [Arr(a["name"], a["url"], a["key"], a["local_dir"], a["app_dir"], a["kind"], a["id"]) for a in app_list(cfg)]


async def connect(cfg):
    """Sign in with the saved session and get everything ready. Raises NotReady."""
    if not cfg.get("channel"):
        raise NotReady("Telegram isn't set up yet.")
    client = make_client(cfg)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise NotReady("Telegarr isn't signed in to Telegram.")
        channel = await find_channel(client, cfg["channel"], cfg.get("channel_id"))
    except BaseException:
        await client.disconnect()
        raise
    drop = Drop(client, channel, make_apps(cfg), cfg.get("min_free_gb", 20), Notifier(cfg), cfg.get("hours"))
    cfg["channel"] = channel.title               # it may have been renamed in Telegram
    # First start: ignore everything already in the channel
    latest = await client.get_messages(channel, limit=1)
    drop.state.use_channel(utils.get_peer_id(channel), latest[0].id if latest else 0)

    @client.on(events.NewMessage(chats=channel))
    async def on_message(event):
        await drop.enqueue(event.message)

    await drop.catch_up()
    log.info('Telegarr %s watching "%s"', __version__, cfg["channel"])
    for app in drop.apps:
        if not storage_ready(app.local_dir):
            log.warning("%s is not available right now", app.local_dir)
    return drop


async def run():
    """Returns True when Telegarr should start again, with a new sign-in or channel."""
    cfg = load_config()
    logs = Logs(cfg)
    logs.start()
    drop, problem = None, ""
    try:
        drop = await connect(cfg)
    except NotReady as e:
        if not cfg.get("web_password"):
            raise SystemExit(f"{e} Run: telegarr setup") from None
        problem = str(e)
        log.warning("%s Open the web UI, or run: telegarr setup", problem)

    from .signin import install_new
    from .web import start_web
    restart = asyncio.Event()
    web = await start_web(drop, cfg, logs, restart, problem)
    if not drop and not web:
        raise SystemExit("Telegram isn't ready and the web UI couldn't start.")
    tasks = [asyncio.ensure_future(restart.wait())]
    if drop:
        tasks += [asyncio.ensure_future(t) for t in (drop.worker(), drop.poll(), drop.watcher(), drop.client.run_until_disconnected())]
    try:
        done, waiting = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in waiting:
            t.cancel()
        if not restart.is_set():
            for t in done:
                t.result()
    finally:
        if web:
            await web.cleanup()
    if not restart.is_set():
        raise SystemExit("Disconnected from Telegram.")
    if drop:
        await asyncio.gather(*tasks, return_exceptions=True)
        await drop.client.disconnect()
    install_new()
    return True
