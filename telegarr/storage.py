"""The download folders: preparing them, checking they are really there, tidying up."""
import shutil
import time
from pathlib import Path

from .config import INCOMING, MARKER


def storage_ready(base):
    """True only when the real storage is there: setup leaves a marker file in the folder,
    so an unmounted share (an empty folder on the local disk) doesn't count."""
    try:
        return (Path(base) / MARKER).is_file()
    except OSError:
        return False


def prepare_folder(path):
    """Get a folder ready. Returns the problem, or None.
    Creates the last level only: a missing parent usually means the storage isn't mounted."""
    p = Path(path)
    if not p.is_absolute():
        return "that isn't a full path (it should start with /)"
    if not p.parent.is_dir():
        return f"{p.parent} doesn't exist. Is the storage mounted?"
    try:
        p.mkdir(exist_ok=True)
        (p / INCOMING).mkdir(exist_ok=True)
        probe = p / INCOMING / "write-test"
        probe.write_text("ok")
        probe.unlink()
        (p / MARKER).write_text("Telegarr checks for this file to know the storage is mounted. Keep it.\n")
    except OSError as e:
        return f"can't write there: {e}"
    return None


def tidy(bases, names, age=1800):
    """Remove folders that Telegarr made for a video, once they are empty for 30+ minutes (age, in seconds). Never looks at any other
    folder, and rmdir can't delete files. Returns the names that are settled: their folder is gone."""
    if not all(map(storage_ready, bases)):
        return []
    settled = []
    for name in names:
        there = False
        for d in (Path(base) / name for base in bases):
            try:
                if d.is_dir() and (not age or time.time() - d.stat().st_mtime > age):      # a share's clock can be off
                    d.rmdir()
            except OSError:
                pass
            there = there or d.is_dir()
        if not there:
            settled.append(name)
    return settled


def move_video(source, base, target):
    """Move a finished download to another app's folder, which can be on another disk."""
    part = Path(base) / INCOMING / f"move-{target.name}"[-200:]
    try:
        shutil.move(source, part)
        target.parent.mkdir(exist_ok=True)
        part.rename(target)
    except OSError:
        if not source.exists() and part.exists():
            shutil.move(part, source)
        raise
    try:
        source.parent.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------- unfinished downloads

CHUNK = 512 * 1024                 # Telegram sends files in pieces of this size
REWIND = 8 * CHUNK                 # the last pieces may not have reached the disk when something broke


def resume_at(part, size):
    """How much of an unfinished download can be kept, in whole pieces. 0 = start over."""
    try:
        have = part.stat().st_size
    except OSError:
        return 0
    return 0 if not size or have > size else max(0, have - REWIND) // CHUNK * CHUNK


def parts_of(base, mid):
    return list((Path(base) / INCOMING).glob(f"{int(mid)}-*.part"))


def drop_parts(bases, keep=None, mid=None):
    """Delete unfinished downloads: of one message, or all but those of the messages to keep."""
    for base in bases:
        try:
            parts = parts_of(base, mid) if mid is not None else [
                p for p in (Path(base) / INCOMING).glob("*.part")
                if not (p.stem.split("-")[0].isdigit() and int(p.stem.split("-")[0]) in keep)
                and time.time() - p.stat().st_mtime > 3600]
            for p in parts:
                p.unlink(missing_ok=True)
        except OSError:
            pass


def delete_video(base, target, size):
    """Delete a finished download that nobody wants. Only that very file, inside our own folder."""
    base = Path(base)
    if not storage_ready(base) or target.is_symlink() or not target.is_file() or target.stat().st_size != size:
        return False
    if target.resolve().parent.parent != base.resolve():
        return False
    target.unlink()
    try:
        target.parent.rmdir()
    except OSError:
        pass
    return True
