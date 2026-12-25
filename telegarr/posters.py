"""Posters for the web UI. The browser only ever asks Telegarr for them: the API key stays here, and no
other site learns what is being looked at."""
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import __version__

HOSTS = ("image.tmdb.org", "artworks.thetvdb.com")     # where Radarr and Sonarr find posters of new titles
BIGGEST = 4 * 1024**2
KEEP = 24 * 1024**2                                    # bytes of posters to hold in memory


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def image_type(data):
    """Trust what the bytes are, not what the server calls them."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def remote_poster(title):
    """The poster's address in a search result, if it is one of the known sites."""
    url = next((i.get("remoteUrl") or "" for i in title.get("images") or [] if i.get("coverType") == "poster"), "")
    try:
        parts = urllib.parse.urlsplit(url)
        known = parts.scheme == "https" and parts.netloc in HOSTS
    except ValueError:
        return None
    # The original can be several MB. This is the same picture, small
    return url.replace("/t/p/original/", "/t/p/w185/") if known else None


class Posters:
    def __init__(self):
        self.found = OrderedDict()           # (app id, web number) -> address, from searches
        self.held, self.size = OrderedDict(), 0
        self.lock = threading.Lock()
        # Its own few threads, so slow pictures never hold up an import
        self.pool = ThreadPoolExecutor(4, "posters")
        self.web = urllib.request.build_opener(NoRedirect)

    def remember(self, app_id, results):
        """Take the addresses out of search results; the page only learns whether there is a poster."""
        for x in results:
            url = x.pop("poster", None)
            x["poster"] = bool(url)
            if url:
                self.found[app_id, x["key"]] = url
        while len(self.found) > 1000:
            self.found.popitem(last=False)
        return results

    def get(self, app, title=None, url=None):
        """The picture for a title in the app's library, or at an address from remote_poster(). None = no poster."""
        key = (app.url, title) if url is None else url
        with self.lock:
            if key in self.held:
                self.held.move_to_end(key)
                return self.held[key]
        try:
            if url is None:
                data = app.picture(f"mediacover/{int(title)}/poster-250.jpg", BIGGEST + 1)
            else:
                req = urllib.request.Request(url, headers={"User-Agent": f"Telegarr/{__version__}"})
                with self.web.open(req, timeout=10) as r:
                    data = r.read(BIGGEST + 1)
        except (OSError, ValueError):
            return None                      # perhaps only for now, so ask again next time
        if len(data) > BIGGEST or not image_type(data):
            return None
        with self.lock:
            if key not in self.held:
                self.held[key] = data
                self.size += len(data)
            while self.size > KEEP:
                self.size -= len(self.held.popitem(last=False)[1])
        return data
