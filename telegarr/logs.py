"""Logging the way Radarr and Sonarr do it: events for the web UI, and log files for each level.

telegarr.txt always holds Info and up. telegarr.debug.txt and telegarr.trace.txt fill up only while the
log level is set to Debug or Trace. A file starts over at 1 MB, or the size in the settings, and the older ones
get a number: telegarr.0.txt is the newest of them. install.sh writes one file for each update, in logs/update.
"""
import logging
import os
import re
from collections import deque
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler

from .config import DATA

FOLDER = DATA / "logs"
TRACE = 5
LEVELS = {"info": logging.INFO, "debug": logging.DEBUG, "trace": TRACE}
DEFAULT = "debug"
FILES = (("telegarr.txt", logging.INFO), ("telegarr.debug.txt", logging.DEBUG), ("telegarr.trace.txt", TRACE))
OLDER = 50                                   # full files to keep of each
MB = 1024**2
SIZES = range(1, 11)                         # MB
KEEP = 2000                                  # events in the web UI
DAYS = 7                                     # and for how long
NAMES = {TRACE: "Trace", logging.DEBUG: "Debug", logging.INFO: "Info", logging.WARNING: "Warn", logging.ERROR: "Error",
         logging.CRITICAL: "Fatal"}
WHERE = {"arr": "Api", "service": "Downloads", "notify": "Connect", "web": "Web", "signin": "Telegram", "logs": "Logs"}
LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d)\|(\w+)\|([^|]*)\|(.*)")
FILE = re.compile(r"(telegarr(?:\.debug|\.trace)?)(?:\.(\d+))?\.txt")
OLD_NAME = re.compile(r"(telegarr(?:\.debug|\.trace)?)\.txt\.(\d+)")                      # up to 0.16
UPDATE = re.compile(r"\d{4}\.\d\d\.\d\d-\d\d\.\d\d(\.\d\d)?\.txt")

logging.addLevelName(TRACE, "Trace")
log = logging.getLogger("telegarr")


def secrets_in(cfg):
    """Everything in the settings that must never end up in a log, longest first."""
    found = {cfg.get("api_hash"), cfg.get("web_password"), cfg.get("radarr_key"), cfg.get("sonarr_key")}
    found |= {a.get("key") for a in cfg.get("apps") or []}
    found |= {s.get("url") for s in (cfg.get("connect") or {}).values() if isinstance(s, dict)}
    return sorted((s for s in found if isinstance(s, str) and len(s) >= 6), key=len, reverse=True)


class Format(logging.Formatter):
    """2026-01-31 18:05:09.4|Info|Downloads|Queued: ..."""

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg                       # the live settings, so a new key is hidden right away

    def clean(self, text):
        for s in secrets_in(self.cfg):
            text = text.replace(s, "(removed)")
        return text

    def parts(self, r):
        """(time, level, component, message, details)"""
        at = datetime.fromtimestamp(r.created)
        where = WHERE.get(r.module, r.module.capitalize()) if r.name.startswith("telegarr") else r.name.split(".")[0].capitalize()
        # One entry is one line: a file name with a line break can't fake another entry
        text = re.sub(r"[\r\n]+", " ", self.clean(r.getMessage()))
        more = self.clean(self.formatException(r.exc_info)) if r.exc_info else ""
        return f"{at:%Y-%m-%d %H:%M:%S}.{at.microsecond // 100000}", NAMES.get(r.levelno, r.levelname), where, text, more

    def format(self, r):
        *line, more = self.parts(r)
        return "|".join(line) + ("\n" + "\n".join("  " + x for x in more.splitlines()) if more else "")


def numbered(name):
    """What the logging module calls telegarr.txt.1 is telegarr.0.txt here, so every device can open it."""
    mt = OLD_NAME.fullmatch(os.path.basename(name))
    return os.path.join(os.path.dirname(name), f"{mt[1]}.{int(mt[2]) - 1}.txt") if mt else name


def oldest_event():
    return f"{datetime.now() - timedelta(days=DAYS):%Y-%m-%d}"


class PrivateFile(RotatingFileHandler):
    def __init__(self, path, size):
        super().__init__(path, maxBytes=size, backupCount=OLDER, encoding="utf-8", delay=True)
        self.namer = numbered

    def _open(self):
        return open(self.baseFilename, self.mode, encoding=self.encoding,
                    opener=lambda path, flags: os.open(path, flags, 0o600))


class Events(logging.Handler):
    """The last events, for the web UI. They come back after a restart, out of telegarr.txt."""

    def __init__(self, form):
        super().__init__(logging.INFO)
        self.setFormatter(form)
        self.list, self.count = deque(maxlen=KEEP), 0

    def put(self, at, level, where, text, more=""):
        self.count += 1
        self.list.append({"id": self.count, "at": at, "level": level, "where": where, "text": text, "more": more})

    def emit(self, record):
        try:
            self.put(*self.formatter.parts(record))
        except Exception:
            self.handleError(record)

    def trim(self):
        while self.list and self.list[0]["at"] < oldest_event():
            self.list.popleft()

    def load(self, folder, since):
        since, texts, lines = max(since, oldest_event()), [], 0
        for name in ("telegarr.txt", *(f"telegarr.{i}.txt" for i in range(OLDER))):    # the newest first
            try:
                text = (folder / name).read_text(encoding="utf-8", errors="replace").splitlines()
            except FileNotFoundError:
                continue
            texts.append(text)
            found = [x for x in text if LINE.fullmatch(x)]
            lines += len(found)
            if lines >= KEEP or found and found[0] <= since:
                break                                # nothing older is needed
        for text in reversed(texts):
            for line in text:
                mt = LINE.fullmatch(line)
                if mt and mt[1] > since:
                    self.put(*mt.groups())
                elif not mt and self.list:
                    self.list[-1]["more"] = (self.list[-1]["more"] + "\n" + line[2:]).strip("\n")


class Logs:
    def __init__(self, cfg, folder=None):
        self.cfg, self.folder = cfg, folder or FOLDER
        self.form = Format(cfg)
        self.events, self.files = Events(self.form), []

    def start(self):
        root = logging.getLogger()
        for h in root.handlers:
            h.setLevel(max(h.level, logging.INFO))       # the system journal stays short
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            for p in sorted(self.folder.glob("telegarr*.txt.*")):
                if OLD_NAME.fullmatch(p.name) and not os.path.exists(numbered(str(p))):
                    p.rename(numbered(str(p)))
            self.events.load(self.folder, self.cleared())
            for name, level in FILES:
                h = PrivateFile(self.folder / name, self.size * MB)
                h.setLevel(level)
                h.setFormatter(self.form)
                self.files.append(h)
        except OSError as e:
            log.warning("Can't write log files: %s", e)
        root.addHandler(self.events)
        self.set_level()

    def stop(self):
        root = logging.getLogger()
        for h in (self.events, *self.files):
            root.removeHandler(h)
            h.close()

    @property
    def level(self):
        return self.cfg.get("log_level") if self.cfg.get("log_level") in LEVELS else DEFAULT

    @property
    def size(self):
        return self.cfg.get("log_size") if self.cfg.get("log_size") in SIZES else SIZES[0]

    def set_level(self):
        want = LEVELS[self.level]
        log.setLevel(want)
        root = logging.getLogger()
        for h in self.files:
            root.removeHandler(h)
            h.maxBytes = self.size * MB
            if h.level >= want:
                root.addHandler(h)

    # ---------------------------------------------------------------- for the web UI

    def cleared(self):
        try:
            return (self.folder / ".cleared").read_text().strip()
        except OSError:
            return ""

    def clear(self):
        """Empty the events. The files stay, just like in Radarr and Sonarr."""
        self.events.list.clear()
        (self.folder / ".cleared").write_text(f"{datetime.now():%Y-%m-%d %H:%M:%S}.9")

    def page(self, level="", before=0, size=50):
        """The newest events first, at or above a level: [event], and whether there are older ones."""
        self.events.trim()
        ranks = list(NAMES.values())
        least = ranks.index(level) if level in ranks else 0
        found = [e for e in reversed(list(self.events.list))
                 if (not before or e["id"] < before) and e["level"] in ranks and ranks.index(e["level"]) >= least]
        return found[:size], len(found) > size

    def place(self, updates):
        return (self.folder / "update", UPDATE) if updates else (self.folder, FILE)

    def listing(self, updates=False):
        out, (folder, pattern) = [], self.place(updates)
        for p in folder.glob("*.txt") if folder.is_dir() else []:
            if pattern.fullmatch(p.name) and p.is_file() and not p.is_symlink():
                s = p.stat()
                out.append({"name": p.name, "size": s.st_size, "at": s.st_mtime})
        return sorted(out, key=lambda f: -f["at"])

    def read(self, name, updates=False):
        """One log file, or None. Only names from the list above, so nothing else can be asked for."""
        if not any(f["name"] == name for f in self.listing(updates)):
            return None
        try:
            data = (self.place(updates)[0] / name).read_bytes()
        except FileNotFoundError:
            return None
        # install.sh wrote these, and doesn't know what to leave out
        return self.form.clean(data.decode("utf-8", "replace")).encode() if updates else data

    def delete(self, updates=False):
        if updates:
            for f in self.listing(True):
                (self.place(True)[0] / f["name"]).unlink(missing_ok=True)
            log.info("Update logs deleted")
            return
        for h in self.files:
            h.acquire()
        try:
            for h in self.files:
                h.close()                                # it opens a fresh file with the next line
                h.stream = None
            for f in self.listing():
                (self.folder / f["name"]).unlink(missing_ok=True)
        finally:
            for h in self.files:
                h.release()
        log.info("Log files deleted")
