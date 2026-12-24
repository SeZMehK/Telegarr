"""Alerts: Discord and Home Assistant webhooks."""
import asyncio
import json
import logging
import re
import urllib.error
import urllib.request

from . import __version__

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


def payload(service, event):
    if service == "homeassistant":
        return event
    embed = {"author": {"name": "Telegarr"}, "title": event["title"][:256], "color": COLORS[event["event"]],
             "description": plain(event["video"])[:1000] + ("\n\n" + plain(event["message"])[:2000] if event["message"] else "")}
    if event["link"]:
        embed["url"] = event["link"]
    # No mentions: a file called "@everyone" must not ping anyone
    return {"username": "Telegarr", "embeds": [embed], "allowed_mentions": {"parse": []}}


def post(service, url, event):
    """One try. Raises OSError with a message that never contains the address."""
    request = urllib.request.Request(url, json.dumps(payload(service, event)).encode(), {
        "Content-Type": "application/json",
        "User-Agent": f"Telegarr (https://github.com/SeZMehK/Telegarr, {__version__})"})
    try:
        with opener.open(request, timeout=20):
            pass
    except urllib.error.HTTPError as e:
        reason = {401: "the webhook was refused", 404: "that webhook doesn't exist any more",
                  429: "too many messages at once"}.get(e.code, "it answered with an error")
        raise OSError(f"{reason} ({e.code})") from None
    except urllib.error.URLError as e:
        raise OSError(f"couldn't reach it: {e.reason}") from None


class Notifier:
    def __init__(self, cfg):
        self.cfg, self.tasks = cfg, set()

    def event(self, kind, title, video, message="", app=""):
        """Send to every service that wants this kind of event, without holding anything up."""
        link = self.cfg.get("link") or ""
        event = {"event": kind, "title": title, "video": video, "message": message, "app": app,
                 "link": f"{link}/#{'history' if kind == 'imported' else 'attention'}" if link else ""}
        for service in SERVICES:
            s = (self.cfg.get("connect") or {}).get(service) or {}
            if s.get("on") and s.get("url") and kind in s.get("triggers", []):
                t = asyncio.ensure_future(self.send(service, s["url"], event))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)

    async def send(self, service, url, event):
        for attempt in range(1, TRIES + 1):
            try:
                return await asyncio.to_thread(post, service, url, event)
            except (OSError, ValueError) as e:
                if attempt == TRIES:
                    log.info("Alert to %s failed: %s", SERVICES[service][0], e)
                else:
                    await asyncio.sleep(10 * attempt)
