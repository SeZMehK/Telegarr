"""Which movie or episode is a video, and where does it belong? Asked before anything is downloaded."""
import re
from dataclasses import dataclass, field
from urllib.parse import quote

from .arr import KINDS, Ask, Attention, ep_label
from .names import EP_TOKEN, is_episode, strip_tags

MIN_SIMILARITY = 0.85      # how alike two titles must be to count as the same, spelled differently
CLEARLY = 0.05             # how much better the best one must be than the next
MOVIE = re.compile(r"^(?P<t>.+?)[\s._\-\(\[]+(?P<y>(19|20)\d{2})(?!\d)")


@dataclass
class Match:
    app: object            # the Radarr or Sonarr it belongs to
    ids: dict              # {"movie": 1} or {"show": 1, "episodes": [2]}
    label: str
    how: str = "Exact name"
    has_file: bool = False
    current: str = ""      # what the file in the library is
    language: dict = field(default=None, repr=False)

    def data(self):
        return {"app": self.app.id, "ids": self.ids, "label": self.label,
                "has_file": self.has_file, "current": self.current}


# ---------------------------------------------------------------- titles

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


def closest(cands, what):
    """cands: [(score, title, thing)]. Everything that is the clear winner, or raises when titles compete."""
    good = sorted((c for c in cands if c[0] >= MIN_SIMILARITY), key=lambda c: -c[0])
    top = [c for c in good if good[0][0] - c[0] < CLEARLY]
    titles = {norm(c[1]): c[1] for c in top}
    if len(titles) > 1:
        raise Ask("unclear", f"'{what}' is close to more than one title: {' / '.join(list(titles.values())[:4])}.")
    return top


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


# ---------------------------------------------------------------- what is in the library

def size_text(n):
    return f"{n / 1024**3:.2f} GB" if n >= 1e9 else f"{max(1, round(n / 1024**2))} MB"


def file_text(f):
    if not f:
        return ""
    quality = ((f.get("quality") or {}).get("quality") or {}).get("name")
    return ", ".join(x for x in (quality, size_text(f["size"]) if f.get("size") else "") if x)


def describe(app, ids, how="You picked it"):
    """Look the movie or episodes up now, so the answer about an existing file is never stale."""
    if app.kind == "radarr":
        m = app.call("GET", f"movie/{int(ids['movie'])}")
        return Match(app, {"movie": m["id"]}, f"{m['title']} ({m['year']})", how, bool(m.get("hasFile")),
                     file_text(m.get("movieFile")), m.get("originalLanguage"))
    s = app.call("GET", f"series/{int(ids['show'])}")
    eps = [app.call("GET", f"episode/{int(i)}") for i in ids["episodes"]]
    if not eps or any(e.get("seriesId") != s["id"] for e in eps):
        raise Attention("That episode belongs to another show.")
    held = [e for e in eps if e.get("hasFile")]
    current = file_text(app.call("GET", f"episodefile/{held[0]['episodeFileId']}")) if held and held[0].get("episodeFileId") else ""
    return Match(app, {"show": s["id"], "episodes": [e["id"] for e in eps]}, f"{s['title']} {ep_label(eps)}", how,
                 bool(held), current, s.get("originalLanguage"))


def refuse_replacing(match, new=""):
    """Only a person can decide to replace a file."""
    if match.has_file:
        raise Ask("have", f"You already have {match.label}. Telegarr never replaces a file by itself.",
                  match=match.data(), new=new)


# ---------------------------------------------------------------- matching

def quality_of(parsed):
    name = (((parsed or {}).get("quality") or {}).get("quality") or {}).get("name")
    return "" if name in (None, "Unknown") else name


def parse(app, name):
    """What the app makes of a file name. Leading channel tags are dropped if they get in the way."""
    first = {}
    for text in dict.fromkeys((name, strip_tags(name))):
        p = app.call("GET", f"parse?title={quote(text)}") or {} if text else {}
        if (p.get("movie") or p.get("series") or {}).get("id"):
            return p
        # No match: keep the reading that at least got the numbers out
        if not first.get("parsedMovieInfo") and not first.get("parsedEpisodeInfo"):
            first = p
    return first


def exact_movie(apps, name):
    """[(app, ids, how)], and what the app reads as the quality."""
    found, quality = [], ""
    for app in apps:
        p = parse(app, name)
        quality = quality or quality_of(p.get("parsedMovieInfo"))
        if (p.get("movie") or {}).get("id"):
            found.append((app, {"movie": p["movie"]["id"]}, "Exact name"))
    return found, quality


def close_movie(apps, name):
    mt = MOVIE.search(strip_tags(name))
    if not mt:
        raise Ask("unclear", "The name isn't recognised, and there's no year in it to go by.")
    title, year = re.sub(r"[._]", " ", mt["t"]).strip(), int(mt["y"])
    cands = []
    for app in apps:
        for m in app.library():
            if m.get("year") == year:
                names = [m.get("title"), m.get("originalTitle")]
                names += [a.get("title") for a in m.get("alternateTitles") or []]
                cands.append((max(similarity(title, n) for n in names), m["title"], (app, m)))
    return [(app, {"movie": m["id"]}, f"Close spelling, {round(score * 100)}%")
            for score, _, (app, m) in closest(cands, f"{title} ({year})")]


def pick_episodes(eps, parsed):
    """The episodes a file name talks about: by number, by running number, or by air date."""
    parsed = parsed or {}
    if parsed.get("episodeNumbers"):
        return [e for e in eps if e["seasonNumber"] == parsed.get("seasonNumber")
                and e["episodeNumber"] in parsed["episodeNumbers"]]
    if parsed.get("absoluteEpisodeNumbers"):
        return [e for e in eps if e.get("absoluteEpisodeNumber") in parsed["absoluteEpisodeNumbers"]]
    if parsed.get("airDate"):
        return [e for e in eps if e.get("airDate") == parsed["airDate"][:10]]
    return []


def show_name(name):
    """The show's name in a file name, with and without a trailing year."""
    clean = strip_tags(name)
    mt = EP_TOKEN.search(clean)
    if not mt or mt.start() == 0:
        return None, None
    title = re.sub(r"[._]", " ", clean[:mt.start()]).strip()
    return title, re.sub(r"[\s(]*\b(19|20)\d{2}\)?\s*$", "", title).strip()


def name_key(name):
    """What the show is called in this file name, in a form that stays the same for every episode."""
    title, plain = show_name(name)
    return title and (norm(plain) or norm(title) or title.lower())


def named(shows, title, bare=False):
    """Shows with exactly this title. bare: ignore a year at the end of the show's own title."""
    want = norm(title)
    return [s for s in shows if want and want == norm(
        re.sub(r"\s*\(\d{4}\)$", "", s.get("title") or "") if bare else s.get("title"))]


def match_episode(apps, name, names=None):
    title, plain = show_name(name)
    parsed = {app.id: parse(app, name) for app in apps}
    quality = next((q for q in (quality_of(p.get("parsedEpisodeInfo")) for p in parsed.values()) if q), "")
    library = {app.id: app.library() for app in apps}
    found = []
    # 0. A person already said what this name means
    known = (names or {}).get(name_key(name))
    if known:
        found = [(app, s, "Remembered name") for app in apps if app.id == known["app"]
                 for s in library[app.id] if s["id"] == known["show"]]
    # 1. The exact title in your own library. This comes first because Sonarr can also know the same
    #    name as another show's nickname, and then its own lookup points at the wrong one.
    if title and not found:
        year = re.search(r"\b(19|20)\d{2}\)?\s*$", title)
        year = int(year[0].strip(") ")) if year else None
        for app in apps:
            same = named(library[app.id], title) or named(library[app.id], title, bare=True) or [
                s for s in (named(library[app.id], plain) if plain != title else []) if s.get("year") == year]
            if len(same) > 1:
                raise Ask("unclear", f"{app.name} has more than one show called {title}: "
                          + " / ".join(f"{s['title']} ({s.get('year')})" for s in same[:4]) + ".", app=app.id)
            found += [(app, s, "Exact name") for s in same]
    # 2. Sonarr's lookup, which knows nicknames and scene names
    if not found:
        for app in apps:
            s = parsed[app.id].get("series") or {}
            if s.get("id"):
                found.append((app, s, "Exact name"))
    # 3. Spelled a little differently
    if not found:
        if not title:
            raise Ask("unclear", "Couldn't read a show name from the file name.")
        cands = [(max(similarity(t, n) for t in (title, plain) for n in
                      [s.get("title")] + [a.get("title") for a in s.get("alternateTitles") or []]), s["title"], (app, s))
                 for app in apps for s in library[app.id]]
        found = [(app, s, f"Close spelling, {round(score * 100)}%") for score, _, (app, s) in closest(cands, title)]
    out = []
    for app, s, how in found:
        p = parsed[app.id]
        if (p.get("series") or {}).get("id") == s["id"] and p.get("episodes"):
            eps = p["episodes"]
        else:
            eps = pick_episodes(app.call("GET", f"episode?seriesId={s['id']}"), p.get("parsedEpisodeInfo"))
        if eps:
            out.append((app, {"show": s["id"], "episodes": [e["id"] for e in eps]}, how))
    if found and not out:
        app, s, _ = found[0]
        info = parsed[app.id].get("parsedEpisodeInfo") or {}
        numbered = info.get("episodeNumbers") or info.get("absoluteEpisodeNumbers") or info.get("airDate")
        why = "doesn't list that episode, or not yet" if numbered else "can't tell which episode it is"
        raise Ask("unclear", f"It looks like {s['title']}, but {app.name} {why}.", app=app.id, single=True, show=s["id"],
                  unlisted=bool(numbered))
    return out, quality


def anime_match(apps, name):
    """Names like '[Group] Show - 05' have no usual episode number. Only trust them for shows that
    Sonarr has as anime and when there's no year, so a movie is never taken for an episode."""
    out = []
    for app in apps:
        try:
            p = parse(app, name)
        except (OSError, ValueError):
            continue                                 # Sonarr being away mustn't hold up movies
        if (p.get("series") or {}).get("seriesType") == "anime" and p.get("episodes"):
            out.append((app, {"show": p["series"]["id"], "episodes": [e["id"] for e in p["episodes"]]}, "Exact name"))
    return out


def check(apps, name, size=0, names=None):
    """The one place a video belongs. Raises Ask when a person has to decide."""
    movies = [a for a in apps if a.kind == "radarr"]
    shows = [a for a in apps if a.kind == "sonarr"]
    tv = is_episode(name)
    kind = "sonarr" if tv else "radarr"
    try:
        if tv:
            need(shows, "a TV episode", kind)
            found, quality = match_episode(shows, name, names)
        else:
            found, quality = exact_movie(movies, name)
            if not found and not MOVIE.search(strip_tags(name)):
                found = anime_match(shows, name)
            if not found:
                need(movies, "a movie", kind)
                found = close_movie(movies, name)
        if not found:
            names = " or ".join(a.name for a in (shows if tv else movies))
            raise Ask("missing", f"{guess_title(name)} isn't in {names} yet.")
        return settle(found, quality, size)
    except Ask as e:
        e.data.setdefault("kind", kind)
        raise


def need(apps, what, kind):
    if not apps:
        raise Ask("unclear", f"This looks like {what}, but {KINDS[kind]} isn't set up.")


def settle(found, quality, size):
    matches = [describe(app, ids, how) for app, ids, how in found]
    if len(matches) > len({m.app.id for m in matches}):
        raise Ask("unclear", f"More than one title fits: {' / '.join(m.label for m in matches[:4])}.")
    if len(matches) > 1:
        raise Ask("where", f"{matches[0].label} is in {' and '.join(m.app.name for m in matches)}. "
                  "Where should this one go?", options=[m.data() for m in matches])
    refuse_replacing(matches[0], ", ".join(x for x in (quality, size_text(size) if size else "") if x))
    return matches[0]
