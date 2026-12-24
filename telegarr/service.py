"""The service: watch the channel, download, import, report back."""
import asyncio
import json
import logging
import shutil
import time
from collections import deque
from pathlib import Path

from telethon import events, utils

from . import __version__
from .arr import (Arr, Attention, DownloadFailed, HasFile, guess_title, import_episode, import_movie, pick_episode,
                  pick_movie)
from .config import INCOMING, MARKER, STATE, load_config, write_private
from .names import is_episode, target_name
from .notify import Notifier
from .storage import storage_ready, tidy
from .telegram import NotReady, find_channel, make_client

ATTEMPTS = 3
CHECK_EVERY = 300                  # seconds between checks for missed messages
SPEED_WINDOW = 15                  # seconds the shown download speed is averaged over
HISTORY = 500                      # how many imports to remember

log = logging.getLogger("telegarr")


class LogBuffer(logging.Handler):
    """The last lines of the log, for the web UI."""

    def __init__(self):
        super().__init__()
        self.lines = deque(maxlen=200)

    def emit(self, record):
        self.lines.append({"at": record.created, "text": record.getMessage()})


class Job:
    """One forwarded video."""

    def __init__(self, mid, stem, ext, size):
        self.id, self.stem, self.ext, self.size = mid, stem, ext, size or 0
        self.tv = is_episode(stem)
        self.app = "Sonarr" if self.tv else "Radarr"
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

    def view(self):
        speed = self.speed()
        eta = (self.size - self.got) / speed if speed and speed >= 1024 and self.size else None
        return {"id": self.id, "name": self.stem + self.ext, "app": self.app, "size": self.size,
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
        self.d.setdefault("history", [])     # newest first

    def use_channel(self, channel_id, latest):
        """Message numbers only mean something within one channel, so a new channel starts fresh."""
        if self.d["channel"] not in (None, channel_id):
            self.d.update(baseline=None, done=[], status={}, attention={})
        self.d["channel"] = channel_id
        if self.d["baseline"] is None:
            self.d["baseline"] = latest
        self.save()

    def save(self):
        self.d["done"] = sorted(set(self.d["done"]))[-2000:]
        self.d["history"] = self.d["history"][:HISTORY]
        write_private(STATE, self.d)

    def finish(self, mid):
        self.d["done"].append(mid)
        if str(mid) not in self.d["attention"]:      # otherwise its message will be updated later
            self.d["status"].pop(str(mid), None)
        self.save()


class Refused(Exception):
    """Something asked for in the web UI can't be done. The text is shown to the person."""


class Drop:
    def __init__(self, client, channel, radarr, sonarr, min_free_gb=20, notifier=None):
        self.client, self.channel = client, channel
        self.apps = {"Radarr": radarr, "Sonarr": sonarr}      # either can be None
        self.min_free = min_free_gb * 1024**3
        self.state = State()
        self.pending, self.queued, self.wake = [], set(), asyncio.Event()
        self.active = self.task = None
        self.busy, self.background = set(), set()
        self.notifier = notifier or Notifier({})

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
            log.info("Couldn't post status: %s", e)

    async def enqueue(self, msg):
        if (msg.id <= self.state.d["baseline"] or msg.id in self.state.d["done"]
                or msg.id in self.queued):
            return
        name = target_name(msg)
        if name:
            await self.add(Job(msg.id, *name, msg.file.size))

    async def add(self, job):
        self.queued.add(job.id)
        self.pending.append(job)
        self.wake.set()
        log.info("Queued: %s%s", job.stem, job.ext)
        await self.say(job.id, f"Queued: {job.stem}")

    async def catch_up(self):
        msgs = await self.client.get_messages(self.channel, limit=500, min_id=self.state.d["baseline"])
        for m in reversed(msgs):
            await self.enqueue(m)

    async def poll(self):
        while True:
            await asyncio.sleep(CHECK_EVERY)
            try:
                await self.catch_up()
            except Exception as e:
                log.info("Check for missed messages failed: %s", e)

    async def wait_for_storage(self, base, job):
        told = False
        while not await asyncio.to_thread(storage_ready, base):
            if not told:
                job.stage = "waiting"
                log.info("%s is not available (no %s file), waiting", base, MARKER)
                await self.say(job.id, f"Waiting for the storage: {job.stem}")
                told = True
            await asyncio.sleep(60)

    async def fetch(self, base, job, target):
        """Download to .incoming, then move into place. Returns False if the message is gone."""
        part = base / INCOMING / f"{job.id}.part"
        for attempt in range(1, ATTEMPTS + 1):
            await self.wait_for_storage(base, job)
            job.stage = "downloading"
            job.got = 0
            job.samples.clear()
            job.progress(0)
            try:
                part.parent.mkdir(exist_ok=True)
                if shutil.disk_usage(base).free < job.size + self.min_free:
                    raise DownloadFailed("Not enough free space. Clear some, then forward it again.")
                # Fetch the message again: file references expire while waiting in the queue
                fresh = await self.client.get_messages(self.channel, ids=job.id)
                if not fresh or not fresh.media:
                    return False
                gb = job.size / 1024**3
                log.info("Downloading %s%s (%.2f GB), attempt %d", job.stem, job.ext, gb, attempt)
                await self.say(job.id, f"Downloading ({gb:.2f} GB): {job.stem}")
                last = time.monotonic()

                async def progress(got, total):
                    nonlocal last
                    job.progress(got)
                    if total and time.monotonic() - last > 60:
                        last = time.monotonic()
                        await self.say(job.id, f"Downloading {got * 100 // total}% of {gb:.2f} GB: {job.stem}")

                with part.open("wb") as f:
                    await self.client.download_media(fresh, file=f, progress_callback=progress)
                got = part.stat().st_size
                if job.size and got != job.size:
                    raise IOError(f"incomplete: {got} of {job.size} bytes")
                target.parent.mkdir(exist_ok=True)
                part.rename(target)
                return True
            except asyncio.CancelledError:
                part.unlink(missing_ok=True)
                raise
            except Attention:
                raise
            except Exception as e:
                log.info("Attempt %d failed for %s: %s", attempt, job.stem, e)
                if attempt < ATTEMPTS:
                    await asyncio.sleep(20 * attempt)
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise DownloadFailed(f"Download failed after {ATTEMPTS} tries. Forward it again to retry.")

    async def handle(self, job):
        app = self.apps[job.app]
        if not app:
            raise Attention(f"This looks like {'a TV episode, but Sonarr' if job.tv else 'a movie, but Radarr'} "
                            "isn't set up.")
        base = Path(app.local_dir)
        target = job.target(base)
        await self.wait_for_storage(base, job)
        if target.exists():
            # Left from an earlier try (e.g. the movie wasn't in Radarr yet): just import it
            if target.stat().st_size != job.size:
                raise Attention("A different file with this name is already waiting. "
                                "Import or delete that one first.")
            log.info("Already downloaded, importing: %s", job.stem)
        elif not await self.fetch(base, job, target):
            log.info("Message was deleted, dropping %s", job.stem)
            return
        job.stage = "importing"                      # from here on it can't be cancelled
        await self.say(job.id, f"Importing into {app.name}: {job.stem}")
        func = import_episode if job.tv else import_movie
        for attempt in range(1, ATTEMPTS + 1):
            try:
                label, how = await asyncio.to_thread(func, app, job.folder(base))
                break
            except (OSError, ValueError) as e:       # includes connection and HTTP errors
                log.info("%s request failed (%d): %s", app.name, attempt, e)
                if attempt == ATTEMPTS:
                    raise Attention(f"{app.name} didn't answer properly ({e}). The file is safe. "
                                    "Forward the video again to retry; it won't download twice.")
                await asyncio.sleep(30 * attempt)
        await self.imported(job, app, label, how)

    async def imported(self, job, app, label, how):
        log.info("Imported [%s]: %s", app.name, label)
        self.state.d["history"].insert(0, {"title": label, "app": app.name, "how": how,
                                           "file": job.stem + job.ext, "at": time.time()})
        # Earlier tries with the same file are settled too
        self.state.d["attention"] = {k: a for k, a in self.state.d["attention"].items()
                                     if (a["stem"], a["ext"]) != (job.stem, job.ext)}
        self.state.save()
        note = "" if how == "Exact name" else f" ({how[0].lower()}{how[1:]})"
        await self.say(job.id, f"Imported: {label}{note}")
        self.notifier.event("imported", "Imported", label, how, app.name)

    async def needs_attention(self, job, why):
        log.info("Needs attention: %s - %s", job.stem, why)
        app = self.apps[job.app]
        try:
            have = bool(app) and await asyncio.to_thread(job.target(app.local_dir).exists)
        except OSError:
            have = False
        self.state.d["attention"][str(job.id)] = {
            "stem": job.stem, "ext": job.ext, "size": job.size, "app": job.app, "why": str(why),
            "downloaded": have, "at": time.time()}
        self.state.save()
        await self.say(job.id, f"Needs attention: {job.stem}\n{why}")
        failed = isinstance(why, DownloadFailed)
        self.notifier.event("failed" if failed else "attention", "Download failed" if failed else "Needs attention",
                            job.stem + job.ext, str(why), job.app)

    async def worker(self):
        while True:
            while not self.pending:
                self.wake.clear()
                await self.wake.wait()
            job = self.active = self.pending.pop(0)
            self.task = asyncio.ensure_future(self.handle(job))
            try:
                await self.task
            except asyncio.CancelledError:
                if not job.cancelled:
                    raise                            # Telegarr itself is stopping
                log.info("Cancelled: %s", job.stem)
                await self.say(job.id, f"Cancelled: {job.stem}")
            except Attention as e:
                await self.needs_attention(job, e)
            except Exception as e:
                log.exception("Unexpected error on %s", job.stem)
                await self.needs_attention(job, f"Unexpected error: {e}")
            finally:
                self.active = self.task = None
            self.state.finish(job.id)
            self.queued.discard(job.id)
            await asyncio.to_thread(tidy, [a.local_dir for a in self.apps.values() if a])

    # ------------------------------------------------ asked for in the web UI

    async def cancel(self, mid):
        for job in self.pending:
            if job.id == mid:
                self.pending.remove(job)
                log.info("Removed from the queue: %s", job.stem)
                await self.say(mid, f"Cancelled: {job.stem}")
                self.state.finish(mid)
                self.queued.discard(mid)
                return
        job = self.active
        if not job or job.id != mid:
            raise Refused("That video isn't in the queue any more.")
        if job.stage == "importing":
            raise Refused("It's already being imported, so it can't be cancelled.")
        job.cancelled = True
        self.task.cancel()

    def entry(self, mid):
        a = self.state.d["attention"].get(str(mid))
        if not a:
            raise Refused("That video is no longer waiting.")
        if mid in self.busy:
            raise Refused("It's already being imported.")
        return a

    async def retry(self, mid):
        a = self.entry(mid)
        if mid in self.queued:
            raise Refused("It's already in the queue.")
        del self.state.d["attention"][str(mid)]
        self.state.d["done"] = [i for i in self.state.d["done"] if i != mid]
        self.state.save()
        await self.add(Job(mid, a["stem"], a["ext"], a["size"]))

    def dismiss(self, mid):
        a = self.entry(mid)
        del self.state.d["attention"][str(mid)]
        self.state.d["status"].pop(str(mid), None)
        self.state.save()
        log.info("Dismissed: %s", a["stem"])

    async def pick(self, mid, ids, replace=False):
        """Import a waiting video as what the person chose. Raises HasFile unless they agreed."""
        a = self.entry(mid)
        app = self.apps[a["app"]]
        if not app:
            raise Refused(f"{a['app']} isn't set up.")
        job = Job(mid, a["stem"], a["ext"], a["size"])
        self.busy.add(mid)
        try:
            if not await asyncio.to_thread(job.target(app.local_dir).exists):
                raise Refused("The downloaded file isn't there. Use Try again to download it.")
            path = f"movie/{ids[0]}" if a["app"] == "Radarr" else f"episode/{ids[1]}"
            if not replace and (await asyncio.to_thread(app.call, "GET", path)).get("hasFile"):
                raise HasFile("There's already a file for this.")
        except BaseException:
            self.busy.discard(mid)
            raise
        func = pick_movie if a["app"] == "Radarr" else pick_episode
        t = asyncio.ensure_future(self.finish_pick(job, app, func, ids))
        self.background.add(t)
        t.add_done_callback(self.background.discard)

    async def finish_pick(self, job, app, func, ids):
        try:
            label, how = await asyncio.to_thread(func, app, job.folder(app.local_dir), *ids)
            await self.imported(job, app, label, how)
            self.state.finish(job.id)
        except Exception as e:
            if not isinstance(e, (Attention, OSError, ValueError)):
                log.exception("Unexpected error on %s", job.stem)
            await self.needs_attention(job, e)
        finally:
            self.busy.discard(job.id)

    def view(self):
        waiting = [{"id": int(k), "name": a["stem"] + a["ext"], "app": a["app"], "why": a["why"],
                    "downloaded": a["downloaded"], "at": a["at"], "busy": int(k) in self.busy,
                    "guess": guess_title(a["stem"])}
                   for k, a in self.state.d["attention"].items()]
        return {"active": self.active.view() if self.active else None,
                "queue": [j.view() for j in self.pending],
                "attention": sorted(waiting, key=lambda a: -a["at"]),
                "history": self.state.d["history"]}


def make_arr(cfg, name):
    k = name.lower()
    if not cfg.get(f"{k}_url"):
        return None
    return Arr(name, cfg[f"{k}_url"], cfg[f"{k}_key"], cfg[f"{k}_local_dir"], cfg.get(f"{k}_app_dir"))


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
    drop = Drop(client, channel, make_arr(cfg, "Radarr"), make_arr(cfg, "Sonarr"),
                cfg.get("min_free_gb", 20), Notifier(cfg))
    cfg["channel"] = channel.title               # it may have been renamed in Telegram
    # First start: ignore everything already in the channel
    latest = await client.get_messages(channel, limit=1)
    drop.state.use_channel(utils.get_peer_id(channel), latest[0].id if latest else 0)

    @client.on(events.NewMessage(chats=channel))
    async def on_message(event):
        await drop.enqueue(event.message)

    await drop.catch_up()
    log.info('Telegarr %s watching "%s"', __version__, cfg["channel"])
    for app in drop.apps.values():
        if app and not storage_ready(app.local_dir):
            log.info("Warning: %s is not available right now", app.local_dir)
    return drop


async def run():
    """Returns True when Telegarr should start again, with a new sign-in or channel."""
    buffer = LogBuffer()
    log.addHandler(buffer)
    cfg = load_config()
    drop, problem = None, ""
    try:
        drop = await connect(cfg)
    except NotReady as e:
        if not cfg.get("web_password"):
            raise SystemExit(f"{e} Run: telegarr setup") from None
        problem = str(e)
        log.info("%s Open the web UI, or run: telegarr setup", problem)

    from .signin import install_new
    from .web import start_web
    restart = asyncio.Event()
    web = await start_web(drop, cfg, buffer, restart, problem)
    if not drop and not web:
        raise SystemExit("Telegram isn't ready and the web UI couldn't start.")
    tasks = [asyncio.ensure_future(restart.wait())]
    if drop:
        tasks += [asyncio.ensure_future(t) for t in (drop.worker(), drop.poll(), drop.client.run_until_disconnected())]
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
