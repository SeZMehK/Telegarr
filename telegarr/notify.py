"""Alerts: Discord and Home Assistant webhooks."""
import asyncio
import json
import logging
import re
import secrets
import urllib.error
import urllib.request

from . import __version__
from .posters import image_type

TRIGGERS = {"attention": "Needs attention", "failed": "Download failed", "imported": "Imported"}
DEFAULT_TRIGGERS = ["attention", "failed"]
SERVICES = {
    "discord": ("Discord", re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+")),
    "homeassistant": ("Home Assistant", re.compile(r"https?://[^/\s?#@]+/api/webhook/[\w.-]+")),
}
COLORS = {"attention": 0xF4BD55, "failed": 0xE5634D, "imported": 0x4DF0B4}
TRIES = 3

log = logging.getLogger("telegarr")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None                      # a webhook address is a secret: never pass it on


opener = urllib.request.build_opener(NoRedirect)


def valid_url(service, url):
    return bool(SERVICES[service][1].fullmatch(url))


def plain(text):
    """Stop Discord from reading file names as formatting."""
    return re.sub(r"([\\*_~`|>\[\]()#])", r"\\\1", text)


def payload(service, event, look=None):
    """look: the name and picture to post under in Discord. Empty ones fall back to the webhook's own."""
    if service == "homeassistant":
        return event
    embed = {"author": {"name": "Telegarr"}, "title": event["title"][:256], "color": COLORS[event["event"]],
             "description": plain(event["video"])[:1000] + ("\n\n" + plain(event["message"])[:2000] if event["message"] else "")}
    if event["link"]:
        embed["url"] = event["link"]
    # No mentions: a file called "@everyone" must not ping anyone
    message = {"embeds": [embed], "allowed_mentions": {"parse": []}}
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


def with_picture(message, image, kind):
    """A Discord message as a form, with the poster inside it. Discord can't reach a poster on your network."""
    message["embeds"][0]["thumbnail"] = {"url": "attachment://poster." + kind}
    edge = secrets.token_hex(16)
    parts = (b'Content-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'
             + json.dumps(message).encode(),
             f'Content-Disposition: form-data; name="files[0]"; filename="poster.{kind}"\r\nContent-Type: image/{kind}\r\n\r\n'
             .encode() + image)
    return (b"".join(b"--" + edge.encode() + b"\r\n" + p + b"\r\n" for p in parts) + b"--" + edge.encode() + b"--\r\n",
            "multipart/form-data; boundary=" + edge)


def post(service, url, event, look=None, image=None):
    """One try. Raises OSError with a message that never contains the address."""
    message = payload(service, event, look)
    kind = image_type(image) if image and service == "discord" else None
    data, form = with_picture(message, image, kind.split("/")[1]) if kind else (json.dumps(message).encode(), "application/json")
    request = urllib.request.Request(url, data, {
        "Content-Type": form,
        "User-Agent": f"Telegarr (https://github.com/SeZMehK/Telegarr, {__version__})"})
    try:
        with opener.open(request, timeout=20):
            pass
    except urllib.error.HTTPError as e:
        reason = {400: "it refused the message. Check the name and avatar", 401: "the webhook was refused", 404: "that webhook doesn't exist any more",
                  429: "too many messages at once"}.get(e.code, "it answered with an error")
        raise OSError(f"{reason} ({e.code})") from None
    except urllib.error.URLError as e:
        raise OSError(f"couldn't reach it: {e.reason}") from None


class Notifier:
    def __init__(self, cfg):
        self.cfg, self.tasks = cfg, set()

    def event(self, kind, title, video, message="", app="", picture=None):
        """Send to every service that wants this kind of event, without holding anything up.
        picture: a function that fetches the poster, for Discord."""
        link = self.cfg.get("link") or ""
        event = {"event": kind, "title": title, "video": video, "message": message, "app": app,
                 "link": f"{link}/#{'history' if kind == 'imported' else 'attention'}" if link else ""}
        for service in SERVICES:
            s = (self.cfg.get("connect") or {}).get(service) or {}
            if s.get("on") and s.get("url") and kind in s.get("triggers", []):
                t = asyncio.ensure_future(self.send(service, s["url"], event, s, picture))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)

    async def send(self, service, url, event, look=None, picture=None):
        image = await asyncio.to_thread(picture) if picture and service == "discord" else None
        for attempt in range(1, TRIES + 1):
            try:
                return await asyncio.to_thread(post, service, url, event, look, image)
            except (OSError, ValueError) as e:
                if attempt == TRIES:
                    log.error("Alert to %s failed: %s", SERVICES[service][0], e)
                else:
                    image = None                     # better without a poster than not at all
                    await asyncio.sleep(10 * attempt)
