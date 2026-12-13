"""Station art: each station's own picture, kept apart from where it is used.

The master is pad/radioN/art/station.png: the uploaded picture, at most 1024 px, for any page
that shows the station (PAD, Now Playing). The MOT slideshow gets its own 320x240 copy,
slides/station-logo.png, made from the master on upload.

Before station art had its own place, the slide was the only copy: current() falls back to it.
"""
from pathlib import Path

from . import images

PADROOT = Path("/home/odr/pad")
MASTER_SIZE = 1024
SLIDE_NAME = "station-logo.png"


def station_dir(number):
    return PADROOT / f"radio{number}"


def master_path(number):
    return station_dir(number) / "art" / "station.png"


def slide_path(number):
    return station_dir(number) / "slides" / SLIDE_NAME


def current(number):
    """The station art file to show, or None: the master, else the old slide-only copy."""
    for path in (master_path(number), slide_path(number)):
        if path.is_file():
            return path
    return None


def url_version(number):
    """The station art's mtime, for cache-busting URLs; None if there is none."""
    path = current(number)
    try:
        return int(path.stat().st_mtime) if path else None
    except OSError:
        return None


def url(number):
    """The station art's URL (/api/station-art/N?v=<mtime>), or None if it has none."""
    if number is None:
        return None
    version = url_version(number)
    return f"/api/station-art/{number}?v={version}" if version is not None else None


def save(number, raw):
    """Store new station art and refresh its slide. Raises images.ImageError."""
    master = images.convert(raw, MASTER_SIZE, MASTER_SIZE, "png")
    slide = images.convert(master, images.SLIDE_W, images.SLIDE_H, "png", letterbox=True)
    images.write_file(master_path(number), master)
    images.write_file(slide_path(number), slide)
