"""Signing in to Telegram and finding the watched channel."""
from telethon import TelegramClient

from .config import SESSION


async def find_channel(client, name):
    async for d in client.iter_dialogs():
        # A channel (not a group) that you created, so nobody else can feed it files
        if (d.is_channel and not d.is_group and d.name == name
                and getattr(d.entity, "creator", False)):
            if getattr(d.entity, "username", None):
                raise SystemExit(f'"{name}" is public. Make it private first.')
            return d.entity
    raise SystemExit(f'No channel named "{name}" that you created was found.')


def make_client(cfg):
    return TelegramClient(str(SESSION), int(cfg["api_id"]), cfg["api_hash"],
                          connection_retries=None, retry_delay=10)
