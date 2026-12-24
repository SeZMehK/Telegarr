"""Matching and importing through the Sonarr / Radarr v3 API."""
import json
import os
import re
import time
import urllib.parse
import urllib.request

from .names import EP_TOKEN, strip_tags

MIN_SIMILARITY = 0.85      # how alike two titles must be for the close-spelling fallback


class Attention(Exception):
    """The video needs a person to look at it."""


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
                        f"({good[0][1]} / {good[1][1]}). Use Manual Import.")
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

    def scan(self, folder, **extra):
        q = urllib.parse.urlencode({"folder": self.to_app(folder), **extra, "filterExistingFiles": "true"},
                                   quote_via=urllib.parse.quote)
        items = self.call("GET", f"manualimport?{q}") or []
        return [i for i in items if not any("sample" in r.lower() for r in reasons(i))]

    def do_import(self, files):
        """Ask for the import, wait for it, and check the files really left the folder."""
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
        # Radarr recognised it. Anything it rejects (e.g. not an upgrade) is left alone.
        m = known[0]["movie"]
        label = f"{m['title']} ({m['year']})"
        files, why = [], []
        for i in known:
            if reasons(i):
                why += reasons(i)
            else:
                files.append(file_entry(i, i["movie"].get("originalLanguage"), movieId=i["movie"]["id"]))
        if not files:
            raise Attention(f"Radarr matched {label} but won't import it: {'; '.join(why)}")
        radarr.do_import(files)
        return label

    # Fallback: close spelling, same year, and only if the movie has no file yet
    mt = re.match(r"^(?P<t>.+?)[\s._\-\(\[]+(?P<y>(19|20)\d{2})(?!\d)", strip_tags(folder.name))
    if not mt:
        raise Attention("Radarr doesn't recognise it and there's no year in the name. Use Manual Import.")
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
    if m.get("hasFile"):
        raise Attention(f"Looks like {label}, which already has a file. Not replacing it. "
                        "Use Manual Import if this one is better.")
    files = [file_entry(i, m.get("originalLanguage"), movieId=m["id"])
             for i in radarr.scan(folder, movieId=m["id"])]
    if not files:
        raise Attention(f"Radarr returned no importable file for {label}.")
    radarr.do_import(files)
    return f"{label} (close spelling, {round(score * 100)}% alike)"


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
            files.append(file_entry(i, i["series"].get("originalLanguage"), seriesId=i["series"]["id"],
                                    episodeIds=[e["id"] for e in i["episodes"]]))
            labels.append(ep_label(i["episodes"]))
        if not files:
            raise Attention(f"Sonarr matched {title} but won't import it. {' | '.join(why)}")
        sonarr.do_import(files)
        return f"{title} {','.join(labels)}"

    # Fallback: close spelling of the show name, and only if the episode has no file yet
    clean = strip_tags(folder.name)
    mt = EP_TOKEN.search(clean)
    if not mt or mt.start() == 0:
        raise Attention("Couldn't read a show name from the file name. Use Manual Import.")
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
    files, labels = [], []
    why = "Sonarr returned no importable file."
    for i in sonarr.scan(folder, seriesId=s["id"]):
        eps = i.get("episodes") or []
        if not eps:
            why = "Sonarr couldn't work out which episode it is. Use Manual Import."
        elif any(e.get("hasFile") for e in eps):
            why = f"{ep_label(eps)} already has a file. Not replacing it."
        else:
            files.append(file_entry(i, s.get("originalLanguage"), seriesId=s["id"],
                                    episodeIds=[e["id"] for e in eps]))
            labels.append(ep_label(eps))
    if not files:
        raise Attention(f"Looks like {label}. {why}")
    sonarr.do_import(files)
    return f"{label} {','.join(labels)} (close spelling, {round(score * 100)}% alike)"
