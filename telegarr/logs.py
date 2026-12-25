"""Logging the way Radarr and Sonarr do it: events for the web UI, and log files for each level.

telegarr.txt always holds Info and up. telegarr.debug.txt and telegarr.trace.txt fill up only while the
log level is set to Debug or Trace. A file starts over at 1 MB, and the older ones get a number.
"""
import logging
import os
import re
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler

from .config import DATA

FOLDER = DATA / "logs"
TRACE = 5
LEVELS = {"info": logging.INFO, "debug": logging.DEBUG, "trace": TRACE}
FILES = (("telegarr.txt", logging.INFO, 5), ("telegarr.debug.txt", logging.DEBUG, 50), ("telegarr.trace.txt", TRACE, 50))
SIZE = 1024**2
KEEP = 2000                                  # events in the web UI
NAMES = {TRACE: "Trace", logging.DEBUG: "Debug", logging.INFO: "Info", logging.WARNING: "Warn", logging.ERROR: "Error",
         logging.CRITICAL: "Fatal"}
WHERE = {"arr": "Api", "service": "Downloads", "notify": "Connect", "web": "Web", "signin": "Telegram", "logs": "Logs"}
LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d)\|(\w+)\|([^|]*)\|(.*)")
FILE = re.compile(r"telegarr(\.debug|\.trace)?\.txt(\.\d+)?")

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


class PrivateFile(RotatingFileHandler):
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

    def load(self, folder, since):
        def age(path):
            return int(path.suffix[1:]) if path.suffix[1:].isdigit() else 0
        for path in sorted(folder.glob("telegarr.txt*"), key=age, reverse=True):       # the oldest first
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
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
            self.events.load(self.folder, self.cleared())
            for name, level, keep in FILES:
                h = PrivateFile(self.folder / name, maxBytes=SIZE, backupCount=keep, encoding="utf-8", delay=True)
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
        return self.cfg.get("log_level") if self.cfg.get("log_level") in LEVELS else "info"

    def set_level(self):
        want = LEVELS[self.level]
        log.setLevel(want)
        root = logging.getLogger()
        for h in self.files:
            root.removeHandler(h)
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
        ranks = list(NAMES.values())
        least = ranks.index(level) if level in ranks else 0
        found = [e for e in reversed(list(self.events.list))
                 if (not before or e["id"] < before) and e["level"] in ranks and ranks.index(e["level"]) >= least]
        return found[:size], len(found) > size

    def listing(self):
        out = []
        for p in self.folder.glob("telegarr*.txt*") if self.folder.is_dir() else []:
            if FILE.fullmatch(p.name) and p.is_file() and not p.is_symlink():
                s = p.stat()
                out.append({"name": p.name, "size": s.st_size, "at": s.st_mtime})
        return sorted(out, key=lambda f: -f["at"])

    def read(self, name):
        """One log file, or None. Only names from the list above, so nothing else can be asked for."""
        if not any(f["name"] == name for f in self.listing()):
            return None
        try:
            return (self.folder / name).read_bytes()
        except FileNotFoundError:
            return None

    def delete(self):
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
