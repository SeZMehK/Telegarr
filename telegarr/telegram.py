"""Signing in to Telegram, and finding or making the watched channel."""
from telethon import TelegramClient, utils
from telethon.tl.functions.channels import CreateChannelRequest

from . import __version__
from .config import SESSION


class NotReady(Exception):
    """Telegram isn't set up, or not any more. The text says what to do."""


def make_client(cfg, session=SESSION):
    # The device name is what you see in Telegram under Settings > Devices
    return TelegramClient(str(session), int(cfg["api_id"]), cfg["api_hash"], connection_retries=None,
                          retry_delay=10, device_model="Telegarr", app_version=__version__)


async def own_channels(client):
    """Private channels (not groups) that you created, so nobody else can feed them files."""
    return [d.entity async for d in client.iter_dialogs()
            if d.is_channel and not d.is_group and getattr(d.entity, "creator", False)
            and not getattr(d.entity, "username", None)]


async def find_channel(client, name, channel_id=None):
    """By its number if we know it, so renaming the channel in Telegram is fine."""
    channels = await own_channels(client)
    for c in channels:
        if channel_id and utils.get_peer_id(c) == channel_id:
            return c
    for c in channels:
        if not channel_id and c.title == name:
            return c
    raise NotReady(f'No private channel named "{name}" that you created was found.')


async def create_channel(client, name):
    made = await client(CreateChannelRequest(title=name, about="Forward videos here for Telegarr.", broadcast=True))
    return made.chats[0]
