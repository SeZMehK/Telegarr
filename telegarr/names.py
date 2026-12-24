"""File names: what to call a video, and whether it is a TV episode."""
import re
from pathlib import Path

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".webm"}

# File name patterns that mean "this is a TV episode"
TV_PATTERNS = [re.compile(p, re.I) for p in (
    r"S\d{1,2}[ ._-]?E\d{1,4}",
    r"(^|[^a-z0-9])\d{1,2}x\d{2,3}([^a-z0-9]|$)",
    r"(^|[^a-z])(Ep|Episode|Epi)[ ._-]*\d{1,4}",
    r"(^|[^a-z0-9])E\d{2,4}([^a-z0-9]|$)",
    r"(19|20)\d{2}[ ._-]\d{2}[ ._-]\d{2}",
    r"(^|[^0-9])\d{2}[ ._-]\d{2}[ ._-](19|20)\d{2}",
)]
EP_TOKEN = re.compile(
    r"[\s._\-\[\(]*(S\d{1,2}[ ._-]?E\d|\d{1,2}x\d{2,3}|(Ep|Episode|Epi)[ ._-]*\d"
    r"|E\d{2,4}([^a-z0-9]|$)|(19|20)\d{2}[ ._-]\d{2}[ ._-]\d{2}"
    r"|\d{2}[ ._-]\d{2}[ ._-](19|20)\d{2})", re.I)


def clean_name(text):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)", text.split(".")[0], re.I):
        text = "_" + text
    return text


def target_name(msg):
    """(folder name, extension) for a video message, or None if it isn't a video."""
    if not msg.file or not msg.document:
        return None
    name = clean_name(msg.file.name or "")
    ext = Path(name).suffix.lower()
    if ext in VIDEO_EXTS:
        stem = name[:-len(ext)]
    else:
        if not (msg.file.mime_type or "").startswith("video/"):
            return None
        ext = (msg.file.ext or "").lower()
        if ext not in VIDEO_EXTS:
            ext = ".mp4"
        # No usable file name: use the first line of the caption
        lines = (msg.message or "").strip().splitlines()
        stem = clean_name(lines[0]) if lines else ""
        cap_ext = Path(stem).suffix.lower()
        if cap_ext in VIDEO_EXTS:
            stem, ext = stem[:-len(cap_ext)], cap_ext
    stem = stem.encode()[:200].decode(errors="ignore").strip(" .")
    return (stem or f"telegram-video-{msg.id}"), ext


def is_episode(stem):
    return any(p.search(stem) for p in TV_PATTERNS)


def strip_tags(name):
    """Drop leading channel tags like '@Channel - ' or '[MS] '."""
    while True:
        out = re.sub(r"^\s*(@\S+|\[[^\]]*\]|\{[^}]*\})[\s._-]*", "", name)
        if out == name:
            return out
        name = out
