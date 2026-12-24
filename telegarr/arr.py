"""Matching and importing through the Sonarr / Radarr v3 API."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .names import EP_TOKEN, strip_tags

MIN_SIMILARITY = 0.85      # how alike two titles must be for the close-spelling fallback


class Attention(Exception):
    """The video needs a person to look at it."""


class DownloadFailed(Attention):
    """The video couldn't be downloaded."""


class HasFile(Attention):
    """There is already a file in the library, and nobody has agreed to replace it."""


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("&", "and"))


def similarity(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


def best_match(cands, what):
    """cands: [(score, label, item)]. Returns the one clear winner, None, or raises."""
    good = sorted((c for c in cands if c[0] >= MIN_SIMILARITY), key=lambda c: -c[0])
    if not good:
        return None
    if len(good) > 1 and good[0][0] - good[1][0] < 0.05:
        raise Attention(f"'{what}' is close to more than one title "
                        f"({good[0][1]} / {good[1][1]}). Pick it yourself in the web UI, or use Manual Import.")
    return good[0]


class Arr:
    """One Sonarr or Radarr. local_dir and app_dir are the same folder, as Telegarr
    sees it and as the app sees it."""

    def __init__(self, name, url, key, local_dir="", app_dir=""):
        self.name, self.url, self.key = name, url.rstrip("/"), key
        self.local_dir = str(local_dir).rstrip("/")
        self.app_dir = str(app_dir or local_dir).rstrip("/")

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
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")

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


def check_app(app):
    """Connection test. Returns the app's version, or raises ValueError with what's wrong."""
    try:
        status = app.call("GET", "system/status", timeout=15)
    except urllib.error.HTTPError as e:
        raise ValueError(f"{app.name} answered with error {e.code}" + (": wrong API key." if e.code == 401 else ".")) from e
    except (OSError, ValueError) as e:
        raise ValueError(f"Couldn't reach {app.name}: {e}") from e
    if not isinstance(status, dict) or status.get("appName") != app.name:
        found = status.get("appName") if isinstance(status, dict) else None
        raise ValueError(f"That's {found or 'something else'}, not {app.name}.")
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


def refuse_replacing_movie(radarr, movie_id, label):
    """Asks Radarr right before importing, so the answer is never stale."""
    if radarr.call("GET", f"movie/{movie_id}").get("hasFile"):
        raise HasFile(f"{label} already has a file. Telegarr never replaces one by itself.")


def refuse_replacing_episodes(sonarr, episode_ids, label):
    for i in episode_ids:
        if sonarr.call("GET", f"episode/{i}").get("hasFile"):
            raise HasFile(f"{label} already has a file. Telegarr never replaces one by itself.")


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


def import_movie(radarr, folder):
    items = radarr.scan(folder)
    if not items:
        raise Attention("Radarr found no video file in the folder.")

    known = [i for i in items if i.get("movie")]
    if known:
        # Radarr recognised it. Anything it rejects is left alone, and so is any existing file:
        # Radarr itself would replace one that it considers an upgrade.
        m = known[0]["movie"]
        label = f"{m['title']} ({m['year']})"
        for i in known:
            refuse_replacing_movie(radarr, i["movie"]["id"], label)
        files, why = [], []
        for i in known:
            if reasons(i):
                why += reasons(i)
            else:
                files.append(file_entry(i, i["movie"].get("originalLanguage"), movieId=i["movie"]["id"]))
        if not files:
            raise Attention(f"Radarr matched {label} but won't import it: {'; '.join(why)}")
        radarr.do_import(files)
        return label, "Exact name"

    # Fallback: close spelling, same year, and only if the movie has no file yet
    mt = re.match(r"^(?P<t>.+?)[\s._\-\(\[]+(?P<y>(19|20)\d{2})(?!\d)", strip_tags(folder.name))
    if not mt:
        raise Attention("Radarr doesn't recognise it and there's no year in the name. Pick it yourself in the web UI, or use Manual Import.")
    title, year = re.sub(r"[._]", " ", mt["t"]).strip(), int(mt["y"])
    cands = []
    for m in radarr.call("GET", "movie"):
        if m.get("year") == year:
            names = [m.get("title"), m.get("originalTitle")]
            names += [a.get("title") for a in m.get("alternateTitles") or []]
            cands.append((max(similarity(title, n) for n in names), f"{m['title']} ({m['year']})", m))
    best = best_match(cands, f"{title} ({year})")
    if not best:
        raise Attention(f"{title} ({year}) isn't in Radarr. Add it there, then forward the video again.")
    score, label, m = best
    refuse_replacing_movie(radarr, m["id"], label)
    radarr.do_import([file_entry(radarr.ours(folder), m.get("originalLanguage"), movieId=m["id"])])
    return label, f"Close spelling, {round(score * 100)}%"


def ep_label(eps):
    return ",".join(f"S{e['seasonNumber']:02}E{e['episodeNumber']:02}" for e in eps)


def import_episode(sonarr, folder):
    items = sonarr.scan(folder)
    if not items:
        raise Attention("Sonarr found no video file in the folder.")

    known = [i for i in items if i.get("series") and i.get("episodes")]
    if known:
        title = known[0]["series"]["title"]
        files, labels, why = [], [], []
        for i in known:
            if reasons(i):
                why.append(f"{ep_label(i['episodes'])}: {'; '.join(reasons(i))}")
                continue
            refuse_replacing_episodes(sonarr, [e["id"] for e in i["episodes"]],
                                      f"{title} {ep_label(i['episodes'])}")
            files.append(file_entry(i, i["series"].get("originalLanguage"), seriesId=i["series"]["id"],
                                    episodeIds=[e["id"] for e in i["episodes"]]))
            labels.append(ep_label(i["episodes"]))
        if not files:
            raise Attention(f"Sonarr matched {title} but won't import it. {' | '.join(why)}")
        sonarr.do_import(files)
        return f"{title} {','.join(labels)}", "Exact name"

    # Fallback: close spelling of the show name, and only if the episode has no file yet
    clean = strip_tags(folder.name)
    mt = EP_TOKEN.search(clean)
    if not mt or mt.start() == 0:
        raise Attention("Couldn't read a show name from the file name. Pick it yourself in the web UI, or use Manual Import.")
    title = re.sub(r"[._]", " ", clean[:mt.start()]).strip()
    title2 = re.sub(r"[\s(]*\b(19|20)\d{2}\)?\s*$", "", title).strip()
    cands = []
    for s in sonarr.call("GET", "series"):
        names = [s.get("title")] + [a.get("title") for a in s.get("alternateTitles") or []]
        cands.append((max(similarity(t, n) for t in (title, title2) for n in names), s["title"], s))
    best = best_match(cands, title)
    if not best:
        raise Attention(f"{title} isn't in Sonarr. Add it there, then forward the video again.")
    score, label, s = best
    item = sonarr.ours(folder)
    # Ask Sonarr which episode the file is, now that we can tell it the show
    asked = sonarr.call("POST", "manualimport", [{
        "path": item["path"], "seriesId": s["id"], "episodeIds": [], "quality": item.get("quality"),
        "languages": item.get("languages") or [], "releaseGroup": item.get("releaseGroup")}])
    eps = (asked[0].get("episodes") if asked else None) or []
    if not eps:
        raise Attention(f"Looks like {label}. Sonarr couldn't work out which episode it is. "
                        "Pick it yourself in the web UI, or use Manual Import.")
    refuse_replacing_episodes(sonarr, [e["id"] for e in eps], f"{label} {ep_label(eps)}")
    sonarr.do_import([file_entry(item, s.get("originalLanguage"), seriesId=s["id"], episodeIds=[e["id"] for e in eps])])
    return f"{label} {ep_label(eps)}", f"Close spelling, {round(score * 100)}%"


# ---------------------------------------------------------------- picked by a person

def pick_movie(radarr, folder, movie_id):
    m = radarr.call("GET", f"movie/{movie_id}")
    radarr.do_import([file_entry(radarr.ours(folder), m.get("originalLanguage"), movieId=m["id"])])
    return f"{m['title']} ({m['year']})", "You picked it"


def pick_episode(sonarr, folder, series_id, episode_id):
    s = sonarr.call("GET", f"series/{series_id}")
    ep = sonarr.call("GET", f"episode/{episode_id}")
    if ep.get("seriesId") != s["id"]:
        raise Attention("That episode belongs to another show.")
    sonarr.do_import([file_entry(sonarr.ours(folder), s.get("originalLanguage"), seriesId=s["id"], episodeIds=[ep["id"]])])
    return f"{s['title']} {ep_label([ep])}", "You picked it"


def search(items, text, limit=30):
    """Movies or shows whose title contains the text, then those spelled most like it."""
    want = norm(text)
    scored = []
    for m in items:
        names = [m.get("title"), m.get("originalTitle")] + [a.get("title") for a in m.get("alternateTitles") or []]
        inside = any(want in norm(n) for n in names) if want else True
        score = max(similarity(text, n) for n in names) if want else 0
        if inside or score >= 0.5:
            scored.append((not inside, -score, m.get("title") or "", m))
    scored.sort(key=lambda x: x[:3])
    return [x[3] for x in scored[:limit]]


def guess_title(name):
    """A starting point for the search box: the name without tags, year, episode or quality."""
    clean = strip_tags(name)
    for pattern in (EP_TOKEN, re.compile(r"[\s._\-\(\[]+(19|20)\d{2}(?!\d)"),
                    re.compile(r"[\s._\-\(\[]+(\d{3,4}p|web|hdrip|bluray)\b", re.I)):
        mt = pattern.search(clean)
        if mt and mt.start() > 0:
            clean = clean[:mt.start()]
    return re.sub(r"[._]", " ", clean).strip()
