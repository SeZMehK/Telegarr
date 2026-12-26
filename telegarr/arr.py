"""Talking to Radarr and Sonarr through their v3 API."""
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from .logs import TRACE

log = logging.getLogger("telegarr")
KINDS = {"radarr": "Radarr", "sonarr": "Sonarr"}


class Attention(Exception):
    """The video needs a person to look at it."""


class DownloadFailed(Attention):
    """The video couldn't be downloaded."""


class Ask(Attention):
    """Telegarr needs an answer. reason: have, missing, where, unclear or rejected."""

    def __init__(self, reason, text, **data):
        super().__init__(text)
        self.reason, self.data = reason, data


class Arr:
    """One Radarr or Sonarr. There can be several of each. local_dir and app_dir are the same folder, as Telegarr
    sees it and as the app sees it."""

    def __init__(self, name, url, key, local_dir="", app_dir="", kind=None, app_id=None):
        self.name, self.url, self.key = name, url.rstrip("/"), key
        self.kind = kind or name.lower()             # "radarr" or "sonarr"
        self.id = app_id or self.kind
        self.local_dir = str(local_dir).rstrip("/")
        self.app_dir = str(app_dir or local_dir).rstrip("/")
        self.cached = (0, None)

    def to_app(self, path):
        return self.app_dir + str(path)[len(self.local_dir):]

    def to_local(self, path):
        if path.startswith(self.app_dir + "/"):
            return self.local_dir + path[len(self.app_dir):]
        return path

    def call(self, method, path, body=None, timeout=180):
        req = urllib.request.Request(
            f"{self.url}/api/v3/{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-Api-Key": self.key, "Content-Type": "application/json"})
        log.log(TRACE, "%s: [%s] /api/v3/%s %s", self.name, method, path, json.dumps(body) if body is not None else "")
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data, answer = r.read(), f"{r.status}.{r.reason}"
        except OSError as e:
            log.debug("%s: [%s] /api/v3/%s: %s", self.name, method, path, e)
            raise
        log.debug("%s: [%s] /api/v3/%s: %s (%d ms)", self.name, method, path, answer, (time.monotonic() - start) * 1000)
        if log.isEnabledFor(TRACE):
            log.log(TRACE, "%s: %s", self.name, data[:3000].decode("utf-8", "replace"))
        return json.loads(data or b"null")

    def picture(self, path, most):
        req = urllib.request.Request(f"{self.url}/api/v3/{path}", headers={"X-Api-Key": self.key})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read(most)

    def recycles(self):
        """What happens to a file that gets replaced: {"bin": is there a Recycling Bin, "days": kept that long, 0 = for good}."""
        c = self.call("GET", "config/mediamanagement", timeout=20)
        return {"bin": bool(c.get("recycleBin")), "days": c.get("recycleBinCleanupDays") or 0}

    def library(self):
        """All its movies or shows. That's slow to fetch, so it is kept for half a minute."""
        at, items = self.cached
        if items is None or time.monotonic() - at > 30:
            items = self.call("GET", "movie" if self.kind == "radarr" else "series")
            self.cached = (time.monotonic(), items)
        return items

    def forget(self):
        self.cached = (0, None)

    def scan(self, folder):
        """The videos in one of our download folders. Never add movieId or seriesId here: Radarr and
        Sonarr then ignore the folder, and list the files already in the library instead."""
        q = urllib.parse.urlencode({"folder": self.to_app(folder), "filterExistingFiles": "true"},
                                   quote_via=urllib.parse.quote)
        items = self.call("GET", f"manualimport?{q}") or []
        return [i for i in items if not any("sample" in r.lower() for r in reasons(i))]

    def ours(self, folder):
        """The one video in a download folder, for when we already know what it is."""
        items = self.scan(folder)
        if len(items) != 1:
            raise Attention(f"{self.name} found {len(items) or 'no'} videos in the folder. It should be exactly one.")
        return items[0]

    def do_import(self, files):
        """Ask for the import, wait for it, and check the files really left the folder."""
        for f in files:
            # Last line of defence: only ever import what Telegarr downloaded, never a library file
            if not f["path"].startswith(self.app_dir + "/") or "/../" in f["path"]:
                raise Attention(f"{self.name} pointed at a file outside the download folder, so nothing was imported.")
        cmd = self.call("POST", "command",
                        {"name": "ManualImport", "importMode": "move", "files": files})
        deadline = time.monotonic() + 1800
        while cmd.get("status") not in ("completed", "failed", "aborted", "cancelled", "orphaned"):
            if time.monotonic() > deadline:
                raise Attention(f"{self.name} is still working on it after 30 minutes. "
                                f"Check Activity in {self.name}.")
            time.sleep(2)
            cmd = self.call("GET", f"command/{cmd['id']}")
        for _ in range(10):
            left = [f for f in files if os.path.exists(self.to_local(f["path"]))]
            if not left:
                return
            time.sleep(1)
        raise Attention(f"{self.name} accepted the import but the file didn't move. "
                        f"Check System > Logs in {self.name}.")


def cause(e):
    """What went wrong with a connection, without the code around it: "Connection refused"."""
    if isinstance(e, urllib.error.HTTPError):
        return str(e)
    reason = getattr(e, "reason", e)
    return getattr(reason, "strerror", None) or str(reason)


def check_app(app):
    """Connection test. Returns the app's version, or raises ValueError with what's wrong."""
    try:
        status = app.call("GET", "system/status", timeout=15)
    except urllib.error.HTTPError as e:
        raise ValueError(f"{app.name} answered with error {e.code}" + (": wrong API key." if e.code == 401 else ".")) from e
    except (OSError, ValueError) as e:
        raise ValueError(f"Couldn't reach {app.name}: {cause(e)}") from e
    if not isinstance(status, dict) or status.get("appName") != KINDS[app.kind]:
        found = status.get("appName") if isinstance(status, dict) else None
        raise ValueError(f"That's {found or 'something else'}, not {KINDS[app.kind]}.")
    return status.get("version")


def app_sees_folder(app):
    """Does the app see the download folder at the path we have for it? None = couldn't check."""
    parent, leaf = os.path.split(app.app_dir)
    q = urllib.parse.urlencode({"path": parent.rstrip("/") + "/", "includeFiles": "false"})
    try:
        listing = app.call("GET", f"filesystem?{q}", timeout=30)
        return leaf in [d.get("name") for d in listing.get("directories") or []]
    except (OSError, ValueError, AttributeError):
        return None


def is_library(app):
    """Is the download folder one of the app's own library folders? That would mix unfinished videos into the library."""
    try:
        return app.app_dir in [f["path"].rstrip("/") for f in app.call("GET", "rootfolder", timeout=30)]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def reasons(item):
    return [r.get("reason") or "" for r in item.get("rejections") or []]


def languages(item, fallback):
    known = [l for l in item.get("languages") or [] if l.get("id", 0) > 0]
    return known or ([fallback] if fallback else item.get("languages") or [])


def file_entry(item, original_language, **ids):
    f = {"path": item["path"], "folderName": item.get("folderName"),
         "quality": item.get("quality"), "languages": languages(item, original_language),
         "releaseGroup": item.get("releaseGroup"), **ids}
    if "seriesId" in ids:
        if item.get("releaseType"):
            f["releaseType"] = item["releaseType"]
    else:
        f["indexerFlags"] = 0
    return f


def ep_label(eps):
    return ",".join(f"S{e['seasonNumber']:02}E{e['episodeNumber']:02}" for e in eps)
