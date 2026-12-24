from types import SimpleNamespace as NS

import pytest

from telegarr.names import is_episode, strip_tags, target_name


def video(name, mime="video/x-matroska", caption="", ext=".mkv"):
    return NS(id=7, message=caption, document=1, file=NS(name=name, mime_type=mime, ext=ext))


@pytest.mark.parametrize("name", [
    "Show.S01E05.1080p", "Show s1e5", "Show 1x05", "Show Ep 245", "Show.Episode.12", "Show.E245.HD",
    "Serial 2026.10.14", "Serial 14-10-2026"])
def test_episode(name):
    assert is_episode(name)


@pytest.mark.parametrize("name", [
    "Movie (2020) 1920x1080", "Movie.2024.1080p.WEB-DL.DDP5.1", "Seven (1995)", "Stepmom 1998"])
def test_movie(name):
    assert not is_episode(name)


@pytest.mark.parametrize("msg,want", [
    (video("A.Movie.2024.1080p.mkv"), ("A.Movie.2024.1080p", ".mkv")),
    (video("../../x:y.mkv"), ("x y", ".mkv")),
    (video(None, "video/mp4", "Film (2020).mkv\njoin us"), ("Film (2020)", ".mkv")),
    (video(None, "video/mp4", "", ".mp4"), ("telegram-video-7", ".mp4")),
    (video("notes.pdf", "application/pdf"), None),
    (video("CON.mkv"), ("_CON", ".mkv"))])
def test_target_name(msg, want):
    assert target_name(msg) == want


def test_long_name_fits_file_system():
    stem, ext = target_name(video("\u0d2e" * 300 + ".mkv"))
    assert len((stem + ext).encode()) <= 255


def test_strip_tags():
    assert strip_tags("[AB] @Channel - Movie (2020)") == "Movie (2020)"
