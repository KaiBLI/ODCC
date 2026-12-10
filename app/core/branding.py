"""The sidebar logo (top left of every page): ODCC's own, or one uploaded under Settings.

The uploaded logo is kept as BRAND_DIR/logo.<png|jpg|webp|gif>. Its type is taken from the file's
own bytes, not its name. SVG is not accepted: opened on its own, an SVG can run script.
"""
from pathlib import Path

BRAND_DIR = Path("/home/odr/opendab-control-center/config/branding")
DEFAULT_LOGO = "/static/img/odcc-logo-transparent.png?v=041f"
MAX_BYTES = 2 * 1024 * 1024
TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


class BrandingError(ValueError):
    pass


def sniff(data):
    """The image type of data from its first bytes, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def current():
    """The uploaded logo's path, or None when ODCC's own is used."""
    for ext in TYPES:
        p = BRAND_DIR / f"logo.{ext}"
        if p.is_file():
            return p
    return None


def save_logo(data):
    """Store an uploaded logo in place of the current one. Raises BrandingError."""
    if not data:
        raise BrandingError("choose an image file first")
    if len(data) > MAX_BYTES:
        raise BrandingError(f"the image is {len(data) / 1048576:.1f} MB; the limit is {MAX_BYTES // 1048576} MB")
    ext = sniff(data)
    if ext is None:
        raise BrandingError("that isn't a PNG, JPEG, WebP or GIF image")
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    tmp = BRAND_DIR / f"logo.{ext}.tmp"
    tmp.write_bytes(data)
    reset(keep=ext)
    tmp.replace(BRAND_DIR / f"logo.{ext}")
    return ext


def reset(keep=None):
    """Remove the uploaded logo (all types but keep), going back to ODCC's own."""
    for ext in TYPES:
        if ext != keep:
            try:
                (BRAND_DIR / f"logo.{ext}").unlink()
            except FileNotFoundError:
                pass


def logo_url():
    """The URL for the sidebar <img>; changes whenever the logo does, so browsers reload it."""
    p = current()
    if p is None:
        return DEFAULT_LOGO
    try:
        return f"/branding/logo?v={p.stat().st_mtime_ns}"
    except OSError:
        return DEFAULT_LOGO


def is_custom():
    return current() is not None
