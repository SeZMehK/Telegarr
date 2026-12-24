"""The download folders: preparing them, checking they are really there, tidying up."""
import os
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


def tidy(bases):
    """Remove per-video folders left empty for 30+ minutes. rmdir can't delete files."""
    for base in map(Path, bases):
        try:
            folders = [d for d in base.iterdir() if d.is_dir() and d.name != INCOMING]
        except OSError:
            continue
        for d in folders:
            try:
                if time.time() - d.stat().st_mtime > 1800:
                    for root, _, files in os.walk(d, topdown=False):
                        if files:
                            break
                        os.rmdir(root)
            except OSError:
                pass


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
