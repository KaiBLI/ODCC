"""Image conversion with ffmpeg (an ODCC dependency already), and file writes the odr user owns.

Station art and album art go through here. The daemons that write them may run as root, and
odr-padenc (as odr) reads the slides, so every file is handed to odr, as dls.txt is.
"""
import os
import subprocess
from pathlib import Path

FFMPEG = "/usr/bin/ffmpeg"
MAX_INPUT = 10 * 1024 * 1024    # bytes; a larger upload or download is refused

# MOT slideshow slides: 320x240 is the size DAB radios show.
SLIDE_W, SLIDE_H = 320, 240


class ImageError(Exception):
    pass


def convert(raw, width, height, fmt, letterbox=False):
    """raw image bytes -> bytes in fmt ("png" or "jpeg"), at most width x height.

    letterbox: exactly width x height, the picture centred on black. Raises ImageError."""
    if not raw:
        raise ImageError("no image data")
    if len(raw) > MAX_INPUT:
        raise ImageError(f"image is larger than {MAX_INPUT // (1024 * 1024)} MB")
    fit = f"scale=w='min(iw,{width})':h='min(ih,{height})':force_original_aspect_ratio=decrease"
    if letterbox:
        fit = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black")
    if fmt == "jpeg":
        # JPEG has no alpha: flatten onto black first. A slide must stay small (~50 kB).
        out = ["-vf", fit + ",format=yuvj420p", "-c:v", "mjpeg", "-q:v", "4", "-f", "image2"]
    else:
        out = ["-vf", fit, "-c:v", "png", "-f", "image2"]
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-frames:v", "1", *out, "pipe:1"]
    try:
        p = subprocess.run(cmd, input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    except FileNotFoundError:
        raise ImageError(f"{FFMPEG} is not installed")
    except subprocess.TimeoutExpired:
        raise ImageError("image conversion took too long")
    if p.returncode != 0 or not p.stdout:
        msg = p.stderr.decode(errors="ignore").strip().splitlines()
        raise ImageError("not an image ffmpeg can read" + (f": {msg[-1]}" if msg else ""))
    return p.stdout


def give_to_odr(path):
    try:
        import pwd
        u = pwd.getpwnam("odr")
        os.chown(path, u.pw_uid, u.pw_gid)
    except Exception:
        pass


def write_file(path, data):
    """Atomic write (odr-padenc never reads half a slide), owned by odr."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    give_to_odr(path.parent)
    # Written beside the folder, not in it: odr-padenc would take a temporary file in the
    # slides folder for a slide. Same file system, so the rename is atomic.
    tmp = path.parent.parent / f".{path.parent.name}-{path.name}.tmp"
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    os.chmod(tmp, 0o664)
    give_to_odr(tmp)
    os.replace(tmp, path)


def remove(path):
    try:
        Path(path).unlink()
        return True
    except FileNotFoundError:
        return False
