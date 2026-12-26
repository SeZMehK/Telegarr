"""Importing a downloaded video, and adding a missing title to Radarr or Sonarr."""
import json
import re
import time
import urllib.error
import urllib.parse

from .arr import Ask, Attention, file_entry, reasons
from .matching import MIN_SIMILARITY, describe, refuse_replacing, similarity
from .posters import remote_poster


def import_video(app, folder, ids, how, replace=False, picked=False):
    """Import the one video in the folder as this movie or episode. Never replaces unless told to."""
    match = describe(app, ids, how)
    if not replace:
        refuse_replacing(match)
    item = app.ours(folder)
    if not picked:
        # When the app itself comes to the same answer, its objections count
        same = ((item.get("movie") or {}).get("id") == match.ids.get("movie") if app.kind == "radarr"
                else sorted(e["id"] for e in item.get("episodes") or []) == sorted(match.ids["episodes"]))
        if same and reasons(item):
            raise Ask("rejected", f"{app.name} matched {match.label} but won't import it: {'; '.join(reasons(item))}",
                      match=match.data())
    known = {"movieId": match.ids["movie"]} if app.kind == "radarr" else {
        "seriesId": match.ids["show"], "episodeIds": match.ids["episodes"]}
    app.do_import([file_entry(item, match.language, **known)])
    return match.label


# ---------------------------------------------------------------- adding titles

def numbers(app):
    """What the app calls a title on the web, and those it already has: {web number: its own id}."""
    what, key = ("movie", "tmdbId") if app.kind == "radarr" else ("series", "tvdbId")
    return what, key, {x[key]: x["id"] for x in app.library() if x.get(key)}


def lookup(app, text):
    """Search the web, through the app, for titles to add."""
    what, key, have = numbers(app)
    found = app.call("GET", f"{what}/lookup?term={urllib.parse.quote(text)}", timeout=60) or []
    return [{"key": x[key], "title": x.get("title") or "", "year": x.get("year") or None,
             "overview": (x.get("overview") or "")[:220], "in_library": have.get(x[key]),
             "poster": remote_poster(x)}
            for x in found[:20] if x.get(key)]


class NotReady(Attention):
    """The app finds the title by name, but can't load it yet. New TheTVDB entries wait for approval first."""


def show_details(app, key):
    """What Sonarr knows about a show it could add, or None while its entry isn't ready."""
    found = app.call("GET", f"series/lookup?term=tvdb%3A{int(key)}", timeout=60) or []
    return next((s for s in found if s.get("tvdbId") == int(key)), None)


def listed(app, text, year=None):
    """Can a title that is called this be added yet? Only a clear match counts, as nobody is looking."""
    for x in lookup(app, text):
        if similarity(text, x["title"]) >= MIN_SIMILARITY and (not year or not x["year"] or abs(x["year"] - year) <= 1):
            if app.kind == "radarr" or x["in_library"] or show_details(app, x["key"]):
                return x
    return None


def choices(app):
    return {"folders": [{"path": f["path"], "free": f.get("freeSpace")} for f in app.call("GET", "rootfolder")
                        if f.get("accessible", True)],
            "profiles": [{"id": p["id"], "name": p["name"]} for p in app.call("GET", "qualityprofile")],
            "tags": sorted(t["label"] for t in app.call("GET", "tag"))}


def tag_ids(app, labels):
    """The app's own numbers for these tags. Tags it doesn't have yet are made."""
    known = {t["label"].lower(): t["id"] for t in app.call("GET", "tag")} if labels else {}
    wanted = list(dict.fromkeys(x.strip().lower() for x in labels))
    for label in wanted:                             # check them all before making any
        if label not in known and not re.fullmatch(r"[a-z0-9-]{1,50}", label):
            raise Attention("A new tag can only have the letters a to z, numbers and dashes.")
    return [known[x] if x in known else app.call("POST", "tag", {"label": x})["id"] for x in wanted]


def add_title(app, key, folder, profile, monitor="none", series_type="standard", tags=()):
    """Add a movie or show without starting a search for it. Returns its id."""
    have = choices(app)
    if folder not in [f["path"] for f in have["folders"]] or profile not in [p["id"] for p in have["profiles"]]:
        raise Attention(f"Pick one of {app.name}'s folders and quality profiles.")
    app.forget()
    what, _, held = numbers(app)
    if int(key) in held:
        return held[int(key)]                        # somebody added it meanwhile
    if app.kind == "radarr":
        x = app.call("GET", f"movie/lookup/tmdb?tmdbId={int(key)}", timeout=60)
        body = {**x, "monitored": monitor != "none", "minimumAvailability": "released",
                "addOptions": {"searchForMovie": False, "monitor": "movieOnly" if monitor != "none" else "none"}}
    else:
        if monitor not in ("none", "future", "all") or series_type not in ("standard", "daily", "anime"):
            raise Attention("Pick what to monitor and the kind of show.")
        x = show_details(app, key)
        if not x:
            raise NotReady(f"{app.name} finds this show by name, but can't load it yet. Its TheTVDB entry is probably "
                           "still waiting for approval. Press the clock to keep checking, and Telegarr alerts you when it can be added.")
        body = {**x, "monitored": monitor != "none", "seasonFolder": True, "seriesType": series_type,
                "monitorNewItems": "none" if monitor == "none" else "all",
                "addOptions": {"monitor": monitor, "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False}}
    body.update(qualityProfileId=profile, rootFolderPath=folder, tags=tag_ids(app, tags))
    body.pop("path", None)
    try:
        app.forget()
        return app.call("POST", what, body)["id"]
    except urllib.error.HTTPError as e:
        raise Attention(f"{app.name} didn't add it: {why(e)}") from e


def why(e):
    try:
        out = json.loads(e.read())
        return "; ".join(x.get("errorMessage", "") for x in out) if isinstance(out, list) else out.get("message", str(e))
    except (ValueError, OSError, AttributeError):
        return str(e)


def episodes_after_adding(app, show, tries=20):
    """A new show gets its episodes a few seconds after it is added."""
    for _ in range(tries):
        eps = app.call("GET", f"episode?seriesId={show}")
        if eps:
            return eps
        time.sleep(2)
    return []
