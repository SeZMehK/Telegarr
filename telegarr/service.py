"""The service: watch the channel, download, import, report back."""
import asyncio
import json
import logging
import shutil
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

from telethon import events, utils

from . import __version__
from .arr import KINDS, Arr, Ask, Attention, DownloadFailed
from .config import INCOMING, MARKER, STATE, app_list, load_config, write_private
from .importing import import_video
from .matching import check, describe, guess_title, refuse_replacing, size_text
from .names import is_episode, target_name
from .notify import Notifier
from .storage import move_video, storage_ready, tidy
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

    def __init__(self, mid, stem, ext, size, choice=None):
        self.id, self.stem, self.ext, self.size = mid, stem, ext, size or 0
        self.choice = choice                 # where it goes: {app, ids, label, how, replace, picked}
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
        for a in self.d["attention"].values():       # from 0.5.0 or older
            if "kind" not in a:
                a.update(app=a["app"].lower(), kind=a["app"].lower(), reason="unclear")
        for x in self.d["history"]:
            x.setdefault("kind", x["app"].lower())

    def use_channel(self, channel_id, latest):
        """Message numbers only mean something within one channel, so a new channel starts fresh."""
        if self.d["channel"] not in (None, channel_id):
            self.d.update(baseline=None, done=[], status={}, attention={}, choices={})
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
        self.d["choices"].pop(str(mid), None)
        if str(mid) not in self.d["attention"]:      # otherwise its message will be updated later
            self.d["status"].pop(str(mid), None)
        self.save()


class Refused(Exception):
    """Something asked for in the web UI can't be done. The text is shown to the person."""


class Drop:
    def __init__(self, client, channel, apps, min_free_gb=20, notifier=None):
        self.client, self.channel = client, channel
        self.apps = apps                                      # every Radarr and Sonarr, as a list
        self.min_free = min_free_gb * 1024**3
        self.state = State()
        self.checking, self.pending, self.queued, self.wake = [], [], set(), asyncio.Event()
        self.asking = asyncio.Lock()                          # one library check at a time
        self.active = None
        self.busy, self.background = set(), set()
        self.notifier = notifier or Notifier({})

    def app(self, app_id):
        app = next((a for a in self.apps if a.id == app_id), None)
        if not app:
            raise Attention("The Radarr or Sonarr it was for is no longer set up.")
        return app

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
        self.wake.set()

    async def check(self, job):
        """Before downloading: do we know what it is, and is there no file for it yet?"""
        try:
            async with self.guarding(job):
                try:
                    await self.identify(job)
                except (OSError, ValueError) as e:
                    if len([a for a in self.apps if a.kind == job.kind]) != 1:
                        raise Attention(f"Couldn't check your libraries ({e}). Try again when they're all running.") from e
                    # Only one place it can go, so download now and match it afterwards
                    log.info("Couldn't check the library for %s, downloading first", job.stem)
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
                    match = await asyncio.to_thread(check, list(self.apps), job.stem, job.size)
                break
            except (OSError, ValueError) as e:       # includes connection and HTTP errors
                log.info("Library check failed (%d): %s", attempt, e)
                if attempt == ATTEMPTS:
                    raise
                await asyncio.sleep(20 * attempt)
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
        if job.choice:
            app = self.app(job.choice["app"])
            if not job.choice.get("replace"):        # it may have got a file while this one waited
                try:
                    match = await asyncio.to_thread(describe, app, job.choice["ids"])
                    refuse_replacing(match, size_text(job.size))
                except (OSError, ValueError) as e:
                    log.info("Couldn't check %s again: %s", app.name, e)
        else:
            app = next((a for a in self.apps if a.kind == job.kind), None)
            if not app:
                raise Attention(f"{KINDS[job.kind]} isn't set up.")
        if not await self.place(job, app):
            log.info("Message was deleted, dropping %s", job.stem)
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
                "Use Try again, or forward the video again; it won't download twice.")

    async def place(self, job, app):
        """Get the video into this app's download folder. Returns False if the message is gone."""
        base = Path(app.local_dir)
        target = job.target(base)
        await self.wait_for_storage(base, job)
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
                log.info("%s request failed (%d): %s", app.name, attempt, e)
                if attempt == ATTEMPTS:
                    raise Attention(self.no_answer(app, e)) from e
                await asyncio.sleep(30 * attempt)
            if storage_ready(app.local_dir) and not target.exists():
                label = c["label"]                   # it did import, only the answer got lost
                break
        await self.imported(job, app, label, c["how"])

    async def imported(self, job, app, label, how):
        log.info("Imported [%s]: %s", app.name, label)
        self.state.d["history"].insert(0, {"title": label, "app": app.name, "kind": app.kind, "how": how,
                                           "file": job.stem + job.ext, "at": time.time()})
        # Earlier tries with the same file are settled too
        self.state.d["attention"] = {k: a for k, a in self.state.d["attention"].items()
                                     if (a["stem"], a["ext"]) != (job.stem, job.ext)}
        self.state.save()
        note = "" if how == "Exact name" else f" ({how[0].lower()}{how[1:]})"
        await self.say(job.id, f"Imported: {label}{note}")
        self.notifier.event("imported", "Imported", label, how, app.name)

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
        log.info("Needs attention: %s - %s", job.stem, why)
        failed = isinstance(why, DownloadFailed)
        ask = why if isinstance(why, Ask) else None
        data = dict(ask.data) if ask else {}
        app_id = (data.get("match") or {}).get("app") or data.pop("app", None) or (job.choice or {}).get("app")
        app = next((a for a in self.apps if a.id == app_id), None)
        kind = app.kind if app else data.get("kind", job.kind)
        have = await asyncio.to_thread(self.downloaded, job.stem, job.ext, job.size)
        self.state.d["attention"][str(job.id)] = {
            **data, "stem": job.stem, "ext": job.ext, "size": job.size, "app": app_id, "kind": kind, "why": str(why),
            "reason": ask.reason if ask else "failed" if failed else "unclear", "downloaded": have, "at": time.time()}
        self.state.save()
        await self.say(job.id, f"Needs attention: {job.stem}\n{why}")
        title = "Download failed" if failed else {"have": "You already have this", "missing": "Not in your library",
                                                  "where": "Where should this go?"}.get(ask and ask.reason, "Needs attention")
        self.notifier.event("failed" if failed else "attention", title, job.stem + job.ext, str(why),
                            app.name if app else KINDS[kind])

    async def worker(self):
        while True:
            while not self.pending:
                self.wake.clear()
                await self.wake.wait()
            job = self.active = self.pending.pop(0)
            job.task = asyncio.ensure_future(self.handle(job))
            try:
                async with self.guarding(job):
                    await job.task
                    self.close(job)
            finally:
                self.active = None
            await asyncio.to_thread(tidy, [a.local_dir for a in self.apps])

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
        self.state.save()

    async def retry(self, mid):
        a = self.entry(mid)
        self.again(mid)
        for app in self.apps:
            app.forget()                             # it may have been added a moment ago
        await self.add(Job(mid, a["stem"], a["ext"], a["size"]))

    def dismiss(self, mid):
        a = self.entry(mid)
        del self.state.d["attention"][str(mid)]
        self.state.d["status"].pop(str(mid), None)
        self.state.save()
        log.info("Dismissed: %s", a["stem"])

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
            return job.view(names.get((job.choice or {}).get("app")))
        waiting = [{"id": int(k), "name": a["stem"] + a["ext"], "app": a["app"] if a["app"] in names else None,
                    "kind": a["kind"], "why": a["why"], "reason": a["reason"], "match": a.get("match"),
                    "options": a.get("options"), "new": a.get("new") or size_text(a["size"] or 0),
                    "downloaded": a["downloaded"], "at": a["at"], "busy": int(k) in self.busy,
                    "guess": guess_title(a["stem"])}
                   for k, a in self.state.d["attention"].items()]
        return {"active": show(self.active) if self.active else None,
                "queue": [show(j) for j in self.pending + self.checking],
                "attention": sorted(waiting, key=lambda a: -a["at"]),
                "history": self.state.d["history"]}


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
    drop = Drop(client, channel, make_apps(cfg), cfg.get("min_free_gb", 20), Notifier(cfg))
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
