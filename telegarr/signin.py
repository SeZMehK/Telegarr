"""Signing in to Telegram from the web UI, by QR code.

The new sign-in uses its own session file, and only takes the place of the current one when
everything has worked. The Two-Step Verification password is never typed into the web page:
'telegarr signin' asks for it in the terminal and hands it over through a private socket."""
import asyncio
import logging

import segno
from telethon import utils
from telethon.errors import (ApiIdInvalidError, ApiIdPublishedFloodError, PasswordHashInvalidError, RPCError,
                             SessionPasswordNeededError)

from .config import CONFIG, DATA, SESSION, write_private
from .telegram import create_channel, make_client, own_channels

NEW = DATA / "telegram-new"
GIVE_UP = 600                      # seconds before an unfinished sign-in is dropped

log = logging.getLogger("telegarr")


class SignInError(Exception):
    """Shown to the person."""


def files(session):
    return [session.with_name(session.name + end) for end in (".session", ".session-journal")]


def remove_new():
    for f in files(NEW):
        f.unlink(missing_ok=True)


def install_new():
    """Make the new sign-in the current one. Both must be closed."""
    new, old = files(NEW), files(SESSION)
    if new[0].exists():
        old[1].unlink(missing_ok=True)
        new[0].replace(old[0])
    remove_new()


class SignIn:
    """At most one sign-in at a time. stage: None > scan > (password) > channel > done"""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = asyncio.Lock()
        self.client = self.follower = self.timer = None
        self.stage, self.url, self.name, self.error = None, "", "", ""
        self.api, self.channels = {}, []

    def view(self):
        v = {"stage": self.stage, "error": self.error, "name": self.name}
        if self.stage == "scan":
            v["qr"] = ["".join("1" if x else "0" for x in row) for row in segno.make(self.url, micro=False).matrix]
        if self.stage == "channel":
            v["channels"] = [{"id": utils.get_peer_id(c), "title": c.title} for c in self.channels]
        return v

    async def start(self, api_id, api_hash):
        async with self.lock:
            await self.drop()
            self.error, self.api = "", {"api_id": api_id, "api_hash": api_hash}
            remove_new()
            self.client = make_client(self.api, NEW)
            try:
                await asyncio.wait_for(self.client.connect(), 30)
                qr = await self.client.qr_login()
            except (ApiIdInvalidError, ApiIdPublishedFloodError):
                await self.drop()
                raise SignInError("Telegram doesn't accept that api_id and api_hash.") from None
            except (OSError, asyncio.TimeoutError, RPCError) as e:
                await self.drop()
                raise SignInError(f"Couldn't start the sign-in: {e or 'Telegram did not answer'}") from None
            self.stage, self.url = "scan", qr.url
            self.follower = asyncio.ensure_future(self.follow(qr))
            self.timer = asyncio.ensure_future(self.give_up())

    async def follow(self, qr):
        """Wait for the scan. Each code only lasts about 30 seconds, so keep making new ones."""
        try:
            while True:
                try:
                    await qr.wait(25)
                    break
                except asyncio.TimeoutError:
                    await qr.recreate()
                    self.url = qr.url
            await self.signed_in()
        except SessionPasswordNeededError:
            self.stage = "password"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("Telegram sign-in failed: %s", e)
            self.follower = None
            await self.drop()
            self.error = f"The sign-in didn't work: {e}"

    async def signed_in(self):
        self.name = getattr(await self.client.get_me(), "first_name", None) or "your account"
        self.channels = await own_channels(self.client)
        self.stage = "channel"

    async def password(self, password):
        async with self.lock:
            if self.stage != "password":
                raise SignInError("No sign-in is waiting for a password. Start one in the web UI first.")
            try:
                await self.client.sign_in(password=password)
            except PasswordHashInvalidError:
                raise SignInError("Telegram says that password is wrong. Try again.") from None
            except RPCError as e:
                raise SignInError(f"Telegram refused: {e}") from None
            await self.signed_in()

    async def finish(self, channel_id=None, create=None):
        """Save the account and channel. Telegarr then restarts into them."""
        async with self.lock:
            if self.stage != "channel":
                raise SignInError("Sign in first.")
            channel = await choose(self.client, self.channels, channel_id, create)
            save_channel(self.cfg, channel, self.api)
            self.stage = "done"
            self.timer.cancel()
            await self.client.disconnect()
            log.info("Signed in to Telegram in the web UI")

    async def give_up(self):
        await asyncio.sleep(GIVE_UP)
        self.timer = None
        await self.cancel()
        self.error = "The sign-in took too long, so it was dropped. Start again when you're ready."

    async def cancel(self):
        async with self.lock:
            self.error = ""
            await self.drop()

    async def drop(self):
        """Forget an unfinished sign-in, and don't leave it behind in Settings > Devices."""
        for t in (self.follower, self.timer):
            if t:
                t.cancel()
        client, stage = self.client, self.stage
        self.client = self.follower = self.timer = self.stage = None
        self.url, self.name, self.channels = "", "", []
        if client and stage != "done":
            try:
                if stage == "channel":
                    await client.log_out()
                await client.disconnect()
            except (OSError, RPCError) as e:
                log.warning("Closing the unfinished sign-in: %s", e)
            remove_new()


async def choose(client, channels, channel_id=None, create=None):
    if create is not None:
        name = " ".join(str(create).split())
        if not 1 <= len(name) <= 100:
            raise SignInError("Give the channel a name of up to 100 characters.")
        try:
            return await create_channel(client, name)
        except RPCError as e:
            raise SignInError(f"Telegram didn't make the channel: {e}") from None
    for c in channels:
        if utils.get_peer_id(c) == channel_id:
            return c
    raise SignInError("Pick a channel from the list.")


def save_channel(cfg, channel, api=None):
    new = {**cfg, **(api or {}), "channel": channel.title, "channel_id": utils.get_peer_id(channel)}
    write_private(CONFIG, new)
    cfg.update(new)


# ---------------------------------------------------------------- the private socket

SOCKET = DATA / "control.sock"


async def open_socket(signin):
    """Lets 'telegarr signin' reach the running service. The data folder is only open to telegarr."""
    from aiohttp import web

    async def password(request):
        try:
            await signin.password(str((await request.json())["password"]))
        except SignInError as e:
            return web.json_response({"error": str(e)}, status=400)
        return web.json_response({"name": signin.name})

    async def stage(request):
        return web.json_response({"stage": signin.stage})
    app = web.Application()
    app.add_routes([web.post("/password", password), web.get("/stage", stage)])
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.UnixSite(runner, str(SOCKET)).start()
    return runner


async def terminal():
    """telegarr signin"""
    import getpass

    import aiohttp
    try:
        async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(str(SOCKET))) as s:
            async with s.get("http://telegarr/stage") as r:
                if (await r.json())["stage"] != "password":
                    raise SystemExit("No sign-in is waiting for a password. Start one in the web UI, under Settings > Telegram.")
            while True:
                pw = getpass.getpass("Your Telegram Two-Step Verification password (hidden as you type): ")
                async with s.post("http://telegarr/password", json={"password": pw}) as r:
                    out = await r.json()
                if r.status == 200:
                    print(f"Signed in as {out['name']}. Go back to the web UI and pick your channel.")
                    return
                print(f"  {out['error']}")
    except aiohttp.ClientConnectionError:
        raise SystemExit("Telegarr isn't running, or its web UI is off. Run: telegarr password") from None
