"""The service: watch the channel, download, import, report back."""
import asyncio
import json
import logging
import os
import shutil
import time
from pathlib import Path

from telethon import events

from . import __version__
from .arr import Arr, Attention, import_episode, import_movie
from .config import INCOMING, MARKER, STATE, load_config, write_private
from .names import is_episode, target_name
from .telegram import find_channel, make_client

ATTEMPTS = 3
CHECK_EVERY = 300                  # seconds between checks for missed messages

log = logging.getLogger("telegarr")


def storage_ready(base):
    """True only when the real storage is there: setup leaves a marker file in the folder,
    so an unmounted share (an empty folder on the local disk) doesn't count."""
    try:
        return (Path(base) / MARKER).is_file()
    except OSError:
        return False


def tidy(bases):
    """Remove per-video folders left empty for 30+ minutes. rmdir can't delete files."""
    for base in map(Path, bases):
        try:
            folders = [d for d in base.iterdir() if d.is_dir() and d.name != INCOMING]
        except OSError:
            continue
        for d in folders:
            try:
                if time.time() - d.stat().st_mtime > 1800:
                    for root, _, files in os.walk(d, topdown=False):
                        if files:
                            break
                        os.rmdir(root)
            except OSError:
                pass


class State:
    """Remembers finished messages, so a restart never repeats one."""

    def __init__(self):
        self.d = json.loads(STATE.read_text()) if STATE.exists() else {}
        self.d.setdefault("baseline", None)
        self.d.setdefault("done", [])
        self.d.setdefault("status", {})      # message id -> id of our status message

    def save(self):
        self.d["done"] = sorted(self.d["done"])[-2000:]
        write_private(STATE, self.d)

    def finish(self, mid):
        self.d["done"].append(mid)
        self.d["status"].pop(str(mid), None)
        self.save()


class Drop:
    def __init__(self, client, channel, radarr, sonarr, min_free_gb=20):
        self.client, self.channel = client, channel
        self.radarr, self.sonarr = radarr, sonarr      # either can be None
        self.min_free = min_free_gb * 1024**3
        self.state = State()
        self.queue, self.queued = asyncio.Queue(), set()

    async def say(self, msg, text):
        """Post or update the one status message for this video."""
        key = str(msg.id)
        try:
            sid = self.state.d["status"].get(key)
            if sid:
                await self.client.edit_message(self.channel, sid, text, parse_mode=None)
            else:
                sent = await self.client.send_message(self.channel, text, reply_to=msg.id, parse_mode=None)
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
            self.queued.add(msg.id)
            self.queue.put_nowait((msg, *name))
            log.info("Queued: %s%s", *name)
            await self.say(msg, f"Queued: {name[0]}")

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

    async def wait_for_storage(self, base, msg, stem):
        told = False
        while not await asyncio.to_thread(storage_ready, base):
            if not told:
                log.info("%s is not available (no %s file), waiting", base, MARKER)
                await self.say(msg, f"Waiting for the storage: {stem}")
                told = True
            await asyncio.sleep(60)

    async def fetch(self, base, msg, stem, ext, target):
        """Download to .incoming, then move into place. Returns False if the message is gone."""
        size = msg.file.size or 0
        part = base / INCOMING / f"{msg.id}.part"
        for attempt in range(1, ATTEMPTS + 1):
            await self.wait_for_storage(base, msg, stem)
            try:
                part.parent.mkdir(exist_ok=True)
                if shutil.disk_usage(base).free < size + self.min_free:
                    raise Attention("Not enough free space. Clear some, then forward it again.")
                # Fetch the message again: file references expire while waiting in the queue
                fresh = await self.client.get_messages(self.channel, ids=msg.id)
                if not fresh or not fresh.media:
                    return False
                gb = size / 1024**3
                log.info("Downloading %s%s (%.2f GB), attempt %d", stem, ext, gb, attempt)
                await self.say(msg, f"Downloading ({gb:.2f} GB): {stem}")
                last = time.monotonic()

                async def progress(got, total):
                    nonlocal last
                    if total and time.monotonic() - last > 60:
                        last = time.monotonic()
                        await self.say(msg, f"Downloading {got * 100 // total}% of {gb:.2f} GB: {stem}")

                with part.open("wb") as f:
                    await self.client.download_media(fresh, file=f, progress_callback=progress)
                got = part.stat().st_size
                if size and got != size:
                    raise IOError(f"incomplete: {got} of {size} bytes")
                target.parent.mkdir(exist_ok=True)
                part.rename(target)
                return True
            except Attention:
                raise
            except Exception as e:
                log.info("Attempt %d failed for %s: %s", attempt, stem, e)
                if attempt < ATTEMPTS:
                    await asyncio.sleep(20 * attempt)
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise Attention(f"Download failed after {ATTEMPTS} tries. Forward it again to retry.")

    async def handle(self, msg, stem, ext):
        tv = is_episode(stem)
        app, func = (self.sonarr, import_episode) if tv else (self.radarr, import_movie)
        if not app:
            raise Attention(f"This looks like {'a TV episode, but Sonarr' if tv else 'a movie, but Radarr'} "
                            "isn't set up.")
        base = Path(app.local_dir)
        folder = base / stem
        target = folder / f"{stem}{ext}"
        await self.wait_for_storage(base, msg, stem)
        if target.exists():
            # Left from an earlier try (e.g. the movie wasn't in Radarr yet): just import it
            if target.stat().st_size != (msg.file.size or 0):
                raise Attention("A different file with this name is already waiting. "
                                "Import or delete that one first.")
            log.info("Already downloaded, importing: %s", stem)
        elif not await self.fetch(base, msg, stem, ext, target):
            log.info("Message was deleted, dropping %s", stem)
            return
        await self.say(msg, f"Importing into {app.name}: {stem}")
        for attempt in range(1, ATTEMPTS + 1):
            try:
                label = await asyncio.to_thread(func, app, folder)
                break
            except (OSError, ValueError) as e:       # includes connection and HTTP errors
                log.info("%s request failed (%d): %s", app.name, attempt, e)
                if attempt == ATTEMPTS:
                    raise Attention(f"{app.name} didn't answer properly ({e}). The file is safe. "
                                    "Forward the video again to retry; it won't download twice.")
                await asyncio.sleep(30 * attempt)
        log.info("Imported [%s]: %s", app.name, label)
        await self.say(msg, f"Imported: {label}")

    async def worker(self):
        while True:
            msg, stem, ext = await self.queue.get()
            try:
                await self.handle(msg, stem, ext)
            except Attention as e:
                log.info("Needs attention: %s - %s", stem, e)
                await self.say(msg, f"Needs attention: {stem}\n{e}")
            except Exception as e:
                log.exception("Unexpected error on %s", stem)
                await self.say(msg, f"Needs attention: {stem}\nUnexpected error: {e}")
            self.state.finish(msg.id)
            self.queued.discard(msg.id)
            await asyncio.to_thread(tidy, [a.local_dir for a in (self.radarr, self.sonarr) if a])


def make_arr(cfg, name):
    k = name.lower()
    if not cfg.get(f"{k}_url"):
        return None
    return Arr(name, cfg[f"{k}_url"], cfg[f"{k}_key"], cfg[f"{k}_local_dir"], cfg.get(f"{k}_app_dir"))


async def run():
    cfg = load_config()
    if not cfg.get("channel"):
        raise SystemExit("Not set up yet. Run: telegarr setup")
    client = make_client(cfg)
    await client.connect()
    if not await client.is_user_authorized():
        raise SystemExit("Not signed in to Telegram. Run: telegarr setup")
    channel = await find_channel(client, cfg["channel"])
    drop = Drop(client, channel, make_arr(cfg, "Radarr"), make_arr(cfg, "Sonarr"),
                cfg.get("min_free_gb", 20))
    if drop.state.d["baseline"] is None:
        # First start: ignore everything already in the channel
        latest = await client.get_messages(channel, limit=1)
        drop.state.d["baseline"] = latest[0].id if latest else 0
        drop.state.save()

    @client.on(events.NewMessage(chats=channel))
    async def on_message(event):
        await drop.enqueue(event.message)

    await drop.catch_up()
    log.info('Telegarr %s watching "%s"', __version__, cfg["channel"])
    for app in (drop.radarr, drop.sonarr):
        if app and not storage_ready(app.local_dir):
            log.info("Warning: %s is not available right now", app.local_dir)
    tasks = [asyncio.create_task(drop.worker()), asyncio.create_task(drop.poll()),
             asyncio.ensure_future(client.run_until_disconnected())]
    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for t in done:
        t.result()
    raise SystemExit("Disconnected from Telegram.")
