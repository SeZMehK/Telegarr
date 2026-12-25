"""Alerts: Discord and Home Assistant webhooks."""
import asyncio
import base64
import json
import logging
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

TRIGGERS = {"attention": "Needs attention", "failed": "Download failed", "imported": "Imported"}
DEFAULT_TRIGGERS = ["attention", "failed"]
SERVICES = {
    "discord": ("Discord", re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")),
    "homeassistant": ("Home Assistant", re.compile(r"https?://[^/\s?#@]+/api/webhook/[\w.-]+")),
}
COLORS = {"attention": 0xF4BD55, "failed": 0xE5634D, "imported": 0x4DF0B4}
TRIES = 3
LOGO = Path(__file__).parent / "static" / "avatar.png"

log = logging.getLogger("telegarr")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None                      # a webhook address is a secret: never pass it on


opener = urllib.request.build_opener(NoRedirect)


def valid_url(service, url):
    return bool(SERVICES[service][1].fullmatch(url))


def plain(text):
    """Stop Discord from reading file names as formatting. Round brackets are left alone: they only mean
    something after a square one, and phones would show the backslash."""
    return re.sub(r"([\\*_~`|>\[\]#])", r"\\\1", text)


def payload(service, event, look=None, poster=None):
    """look: the name and picture to post under in Discord. Empty ones fall back to the webhook's own.
    poster: its public address. Never attach a picture: phones then only say "Sent an image"."""
    if service == "homeassistant":
        return {k: v for k, v in event.items() if k != "short"}
    embed = {"author": {"name": "Telegarr"}, "title": event["title"][:256], "color": COLORS[event["event"]],
             "description": plain(event["video"])[:1000]}
    if event["event"] == "imported" and event["message"]:
        embed["description"] += "\n\n" + plain(event["message"])[:200]      # how it was matched
    icon = (look or {}).get("icon") or (look or {}).get("avatar")
    if icon:
        embed["author"]["icon_url"] = icon
    if poster:
        embed["thumbnail"] = {"url": poster}
    if event["link"]:
        embed["url"] = event["link"]
    # No mentions: a file called "@everyone" must not ping anyone
    message = {"content": plain(event.get("short") or event["message"] or event["video"])[:1500],
               "embeds": [embed], "allowed_mentions": {"parse": []}}
    look = look or {}
    if look.get("username", "Telegarr"):
        message["username"] = look.get("username", "Telegarr")
    if look.get("avatar"):
        message["avatar_url"] = look["avatar"]
    return message


def look_problem(username, avatar):
    """What Discord would refuse, or None."""
    if len(username) > 80:
        return "the name can be 80 characters at most"
    if re.search(r"discord|clyde", username, re.I) or username.lower() in ("everyone", "here"):
        return "Discord doesn't allow that name. It can't contain “discord” or “clyde”"
    if avatar and (len(avatar) > 2000 or not re.fullmatch(r"https?://[^/\s?#@]+/\S+", avatar)):
        return "the avatar must be the address of a picture, like https://example.com/picture.png"
    return None


def call(url, data, method="POST"):
    """One request to a webhook. Raises OSError with a message that never contains the address."""
    request = urllib.request.Request(url, json.dumps(data).encode(), {
        "Content-Type": "application/json",
        "User-Agent": f"Telegarr (https://github.com/SeZMehK/Telegarr, {__version__})"}, method=method)
    try:
        with opener.open(request, timeout=20) as r:
            return r.read(100_000)
    except urllib.error.HTTPError as e:
        reason = {400: "it refused the message. Check the name and avatar", 401: "the webhook was refused", 404: "that webhook doesn't exist any more",
                  429: "too many messages at once"}.get(e.code, "it answered with an error")
        raise OSError(f"{reason} ({e.code})") from None
    except urllib.error.URLError as e:
        raise OSError(f"couldn't reach it: {e.reason}") from None


def post(service, url, event, look=None, poster=None):
    """One try. Raises OSError."""
    call(url, payload(service, event, look, poster))


def give_logo(url):
    """Make Telegarr's logo the picture of a Discord webhook. Discord then hosts it, which is the only way to
    show it beside our name: it needs a public address. Returns that address."""
    picture = base64.b64encode(LOGO.read_bytes()).decode()
    try:
        hook = json.loads(call(url, {"avatar": "data:image/png;base64," + picture}, "PATCH"))
        number, avatar = str(hook["id"]), hook["avatar"] or ""
    except (ValueError, KeyError, TypeError):
        raise OSError("its answer made no sense") from None
    if not re.fullmatch(r"\d+", number) or not re.fullmatch(r"\w+", avatar):
        raise OSError("its answer made no sense")
    return f"https://cdn.discordapp.com/avatars/{number}/{avatar}.png"


class Notifier:
    def __init__(self, cfg):
        self.cfg, self.tasks = cfg, set()

    def event(self, kind, title, video, message="", app="", picture=None, short=""):
        """Send to every service that wants this kind of event, without holding anything up.
        picture: a function that finds the poster's address, for Discord. short: the text to see on a phone."""
        link = self.cfg.get("link") or ""
        event = {"event": kind, "title": title, "video": video, "message": message, "app": app, "short": short,
                 "link": f"{link}/#{'history' if kind == 'imported' else 'attention'}" if link else ""}
        for service in SERVICES:
            s = (self.cfg.get("connect") or {}).get(service) or {}
            if s.get("on") and s.get("url") and kind in s.get("triggers", []):
                t = asyncio.ensure_future(self.send(service, s["url"], event, s, picture))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)

    async def send(self, service, url, event, look=None, picture=None):
        poster = await asyncio.to_thread(picture) if picture and service == "discord" else None
        for attempt in range(1, TRIES + 1):
            try:
                return await asyncio.to_thread(post, service, url, event, look, poster)
            except (OSError, ValueError) as e:
                if attempt == TRIES:
                    log.error("Alert to %s failed: %s", SERVICES[service][0], e)
                else:
                    poster = None                     # better without a poster than not at all
                    await asyncio.sleep(10 * attempt)
