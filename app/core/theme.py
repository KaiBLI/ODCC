"""The UI accent theme (Settings): ODCC's orange, or one of a few predefined gradients.

ODCC's orange is written straight into some eighty stylesheets, so a theme is not a set of variables:
the stylesheets are recoloured as they are served. Every accent orange (any hex, rgb() or rgba() colour
whose hue lies between red-orange and amber) is mapped onto the theme's gradient: the redder the orange,
the further towards the gradient's second colour. Its lightness and saturation relative to the plain
accent are kept, so dark orange tints stay dark and faint rgba() washes stay faint. Status colours are
left alone: reds, ambers (warnings) and greens fall outside that hue range.

On top of that, theme_css() gives the main highlights (the active sidebar link, orange buttons) a real
gradient from the theme's first colour to its second.

The chosen theme is kept in BRAND_DIR/theme.json, next to the uploaded logo.
"""
import colorsys
import json
import re
from pathlib import Path

from . import branding

DEFAULT = "ember"

# id: (name, first colour, second colour). Ember is ODCC's own orange and leaves the CSS untouched.
PRESETS = {
    "ember":   ("Ember (ODCC orange)", "#ff8518", "#ff5200"),
    "sunset":  ("Sunset", "#ffa43c", "#ff3d7f"),
    "rose":    ("Rose", "#ff7eb6", "#d6337a"),
    "violet":  ("Violet", "#c07bff", "#6a3dff"),
    "ocean":   ("Ocean", "#38c8ff", "#2363ff"),
    "lagoon":  ("Lagoon", "#3fe6d2", "#0e93a8"),
    "aurora":  ("Aurora", "#5ef2a0", "#1aa6e0"),
    "steel":   ("Steel", "#b8c8dc", "#6b84a3"),
}

# Hues (degrees) counted as accent orange. Below: reds (errors). Above: ambers (#ffb020, #e4aa2e: warnings).
HUE_LOW, HUE_HIGH = 10.0, 38.0
# Within that range, an amber-ish orange maps to the first colour, a red-orange to the second.
HUE_FIRST, HUE_SECOND = 34.0, 14.0
PLAIN_LIGHTNESS = 0.52

COLOUR = re.compile(
    r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b"
    r"|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(?:,\s*[\d.]+%?\s*)?\)"
)

_cache = {}


def _file():
    return Path(branding.BRAND_DIR) / "theme.json"


def current():
    """The id of the theme in use (the default when none is set or the file is unreadable)."""
    try:
        theme = json.loads(_file().read_text()).get("theme")
    except (OSError, ValueError, AttributeError):
        return DEFAULT
    return theme if theme in PRESETS else DEFAULT


def save(theme):
    if theme not in PRESETS:
        raise ValueError("unknown theme")
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"theme": theme}))
    tmp.replace(path)


def presets():
    """[{id, name, a, b}] for the Settings page."""
    return [{"id": k, "name": n, "a": a, "b": b} for k, (n, a, b) in PRESETS.items()]


def _rgb(hexcode):
    h = hexcode.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def map_rgb(r, g, b, theme):
    """(r, g, b) recoloured for theme, or None when it is not an accent orange."""
    hue, light, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    deg = hue * 360
    if not (HUE_LOW <= deg <= HUE_HIGH) or sat < 0.35 or not (0.06 <= light <= 0.94):
        return None
    _, a, z = PRESETS[theme]
    f = min(1.0, max(0.0, (HUE_FIRST - deg) / (HUE_FIRST - HUE_SECOND)))
    ca, cz = _rgb(a), _rgb(z)
    mixed = [(ca[i] + (cz[i] - ca[i]) * f) / 255 for i in range(3)]
    mh, ml, ms = colorsys.rgb_to_hls(*mixed)
    nl = min(0.97, max(0.03, ml + (light - PLAIN_LIGHTNESS)))
    ns = ms * min(1.0, sat / 0.95)
    out = colorsys.hls_to_rgb(mh, nl, ns)
    return tuple(round(v * 255) for v in out)


def _replace(match, theme):
    text = match.group(0)
    if text.startswith("#"):
        h = text[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        alpha = h[6:8]
        new = map_rgb(r, g, b, theme)
        return text if new is None else "#%02x%02x%02x%s" % (*new, alpha)
    parts = [p.strip() for p in text[text.index("(") + 1:-1].split(",")]
    r, g, b = (int(p) for p in parts[:3])
    if max(r, g, b) > 255:
        return text
    new = map_rgb(r, g, b, theme)
    if new is None:
        return text
    if len(parts) == 4:
        return "rgba(%d,%d,%d,%s)" % (*new, parts[3])
    return "rgb(%d,%d,%d)" % new


def recolor(css, theme):
    """css with its accent oranges mapped onto theme (unchanged for the default)."""
    if theme == DEFAULT or theme not in PRESETS:
        return css
    return COLOUR.sub(lambda m: _replace(m, theme), css)


def stylesheet(path, theme):
    """The bytes of the stylesheet at path, recoloured for theme; cached per file version."""
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size, theme)
    hit = _cache.get(key)
    if hit is None:
        css = path.read_text(encoding="utf-8", errors="replace")
        hit = recolor(css, theme).encode("utf-8")
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = hit
    return hit


def _rgba(hexcode, alpha):
    return "rgba(%d,%d,%d,%s)" % (*_rgb(hexcode), alpha)


def theme_css(theme=None):
    """Extra CSS giving the main highlights the theme's gradient; empty for the default."""
    theme = theme or current()
    if theme == DEFAULT or theme not in PRESETS:
        return ""
    _, a, b = PRESETS[theme]
    grad = f"linear-gradient(135deg,{a},{b})"
    return (
        f":root{{--odcc-theme-a:{a};--odcc-theme-b:{b};--odcc-theme-gradient:{grad}}}"
        f".sidebar .nav a.active,.nav a.active{{background:linear-gradient(90deg,{_rgba(a, .30)},{_rgba(b, .07)})!important;"
        f"border-color:{_rgba(a, .55)}!important;box-shadow:inset 3px 0 0 {a}!important}}"
        f".button.orange,.orangebtn,.pad-btn.orange,.service-logo{{background:{grad}!important;color:#fff!important}}"
        f".tag.orange{{background:linear-gradient(90deg,{_rgba(a, .20)},{_rgba(b, .14)})!important}}"
    )
