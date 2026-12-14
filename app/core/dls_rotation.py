"""DLS rotation: what each station's dls.txt shows, and when.

Each station rotates through a set of lines:
  * now playing: the stream's ICY title in AUTO mode, the manual text in MANUAL mode
    (with DL+ artist/title tags when both are known), after an optional prefix such as
    "Now playing:",
  * its own custom lines,
  * a date/time + weather line from a central weather location,
  * the top N headlines of each central RSS/Atom feed assigned to it.
An optional top-of-hour line replaces the rotation for the first N seconds of every hour.

Settings live in project.json:
  project["dls"]   = {"feeds": [...], "weather": [...]}      central sources
  service["dls"]   = {"rotate_interval": 30, "lines": [...], ...}   per station
The metadata engine (scripts/odcc_metadata_engine.py) is the only writer of dls.txt.
"""
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DLS_MAX = 128
MAX_BODY = 1_000_000
MAX_LINES = 50
MAX_FEED_COUNT = 20
DLP_ITEM_TITLE = 1   # DL Plus content types
DLP_ITEM_ARTIST = 4
USER_AGENT = "OpenDAB-Control-Center"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_WC_TEMPLATE = "{date} {time} {tz} | {temp}{unit} {conditions}"
DEFAULT_WC_FALLBACK = "{date} {time} {tz}"
DEFAULT_FEED_PREFIX = "News: "
NOW_PLAYING_MODES = ("rotate", "priority", "off")
NOW_PLAYING_PREFIX_MAX = 40
STATION_DEFAULTS = {
    "rotate_interval": 30,
    "lines": [],
    "top_of_hour_text": "",
    "top_of_hour_duration": 120,
    "now_playing": "rotate",
    "now_playing_prefix": "",
    "swap_artist_title": False,
    "now_playing_needs_art": False,
    "weather": "",
    "feeds": [],
}
# WMO weather interpretation codes (used by Open-Meteo), kept short for DLS
WMO_CODES = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Light showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm, hail", 99: "Thunderstorm, hail",
}


# --------------------------------------------------------------------------
# Entries and the dls.txt format read by ODR-PadEnc
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    text: str
    tags: tuple = ()  # "type start length-1"

    def render(self) -> str:
        if self.tags:
            head = ["##### parameters { #####", "DL_PLUS=1"]
            head += [f"DL_PLUS_TAG={t}" for t in self.tags]
            head.append("##### parameters } #####")
            return "\n".join(head + [self.text]) + "\n"
        return self.text + "\n"


def fit_dls(text: str, limit: int = DLS_MAX) -> str:
    """Collapse whitespace and trim to the DLS limit on a word boundary."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 3].rstrip()
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "..."


def now_playing_entry(artist: str = "", title: str = "", text: str = "",
                      prefix: str = "") -> Entry | None:
    """'Artist - Title' with DL+ artist/title tags, or free text without tags. A prefix
    ("Now playing:") goes in front, followed by one space; the DL+ tags still mark just the
    artist and the title."""
    artist, title = " ".join((artist or "").split()), " ".join((title or "").split())
    lead = " ".join((prefix or "").split())
    lead = lead + " " if lead else ""
    if artist and title:
        full = f"{lead}{artist} - {title}"
        if len(full) <= DLS_MAX:
            start = len(lead) + len(artist) + 3
            return Entry(full, (f"{DLP_ITEM_ARTIST} {len(lead)} {len(artist) - 1}",
                                f"{DLP_ITEM_TITLE} {start} {len(title) - 1}"))
        return Entry(fit_dls(full))
    body = " ".join((text or title or artist or "").split())
    return Entry(fit_dls(lead + body)) if body else None


# --------------------------------------------------------------------------
# Settings validation (used by the web app on save and the engine on load)
# --------------------------------------------------------------------------
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def _slug(text, fallback):
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:40].strip("-")
    return s or fallback


def _unique_id(raw, name, used, fallback):
    i = str(raw or "").strip().lower()
    if not _ID_RE.match(i):
        i = _slug(name, fallback)
    base, n = i, 2
    while i in used:
        i = f"{base[:36]}-{n}"
        n += 1
    used.add(i)
    return i


def _http_url(where, url):
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"{where}: URL must start with http:// or https://")
    return url


def _check_template(where, t):
    try:
        t.format_map(_Safe(n=1, total=1))
    except Exception as e:
        raise ValueError(f"{where}: bad template {t!r}: {e}")
    return t


def _num(where, v, lo, hi, cast=float):
    try:
        x = cast(v)
    except (TypeError, ValueError):
        raise ValueError(f"{where} must be a number")
    if not lo <= x <= hi:
        raise ValueError(f"{where} must be between {lo} and {hi}")
    return x


def normalize_central(raw) -> dict:
    """Validated central sources: {"feeds": [...], "weather": [...]}. Raises ValueError."""
    raw = raw if isinstance(raw, dict) else {}
    used, feeds = set(), []
    for k, f in enumerate(raw.get("feeds") or [], 1):
        if not isinstance(f, dict):
            raise ValueError(f"feed {k}: bad entry")
        name = str(f.get("name") or "").strip() or f"Feed {k}"
        where = f"feed '{name}'"
        feeds.append({
            "id": _unique_id(f.get("id"), name, used, f"feed{k}"),
            "name": name,
            "url": _http_url(where, f.get("url")),
            "prefix": _check_template(where, str(f.get("prefix", DEFAULT_FEED_PREFIX))),
            "poll_interval": int(_num(f"{where} poll interval", f.get("poll_interval", 600), 60, 86400)),
        })

    used, weather = set(), []
    for k, w in enumerate(raw.get("weather") or [], 1):
        if not isinstance(w, dict):
            raise ValueError(f"weather location {k}: bad entry")
        name = str(w.get("name") or "").strip() or f"Location {k}"
        where = f"weather location '{name}'"
        tzname = str(w.get("timezone") or "UTC").strip()
        try:
            ZoneInfo(tzname)
        except Exception:
            raise ValueError(f"{where}: unknown time zone {tzname!r}")
        units = str(w.get("units") or "metric").lower()
        if units not in ("metric", "imperial"):
            raise ValueError(f"{where}: units must be metric or imperial")
        weather.append({
            "id": _unique_id(w.get("id"), name, used, f"loc{k}"),
            "name": name,
            "latitude": _num(f"{where} latitude", w.get("latitude"), -90, 90),
            "longitude": _num(f"{where} longitude", w.get("longitude"), -180, 180),
            "timezone": tzname,
            "units": units,
            "hour12": bool(w.get("hour12", False)),
            "place": str(w.get("place") or "").strip(),
            "template": _check_template(where, str(w.get("template") or DEFAULT_WC_TEMPLATE)),
            "fallback_template": _check_template(
                where, str(w.get("fallback_template") or DEFAULT_WC_FALLBACK)),
        })
    return {"feeds": feeds, "weather": weather}


def normalize_station(raw, central: dict, strict: bool = True) -> dict:
    """Validated per-station settings. Unknown feed/weather ids raise (strict) or are dropped."""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(STATION_DEFAULTS)
    out["rotate_interval"] = int(_num("Rotate interval", raw.get("rotate_interval", 30), 5, 3600))
    lines = []
    for line in raw.get("lines") or []:
        text = " ".join(str(line.get("text", "") if isinstance(line, dict) else line).split())
        if not text:
            continue
        if len(text) > DLS_MAX:
            raise ValueError(f"line is {len(text)} characters, DLS allows {DLS_MAX}: {text[:40]}...")
        lines.append(text)
    if len(lines) > MAX_LINES:
        raise ValueError(f"at most {MAX_LINES} lines")
    out["lines"] = lines

    toh = " ".join(str(raw.get("top_of_hour_text") or "").split())
    if len(toh) > DLS_MAX:
        raise ValueError(f"top-of-hour text is {len(toh)} characters, DLS allows {DLS_MAX}")
    out["top_of_hour_text"] = toh
    out["top_of_hour_duration"] = int(_num("Top-of-hour duration",
                                           raw.get("top_of_hour_duration", 120), 5, 3599))

    np = str(raw.get("now_playing") or "rotate").lower()
    if np not in NOW_PLAYING_MODES:
        raise ValueError("now playing must be rotate, priority or off")
    out["now_playing"] = np
    prefix = " ".join(str(raw.get("now_playing_prefix") or "").split())
    if len(prefix) > NOW_PLAYING_PREFIX_MAX:
        raise ValueError(f"now playing prefix is {len(prefix)} characters, at most {NOW_PLAYING_PREFIX_MAX}")
    out["now_playing_prefix"] = prefix
    # For streams whose ICY title reads "Title - Artist" instead of "Artist - Title".
    out["swap_artist_title"] = bool(raw.get("swap_artist_title", False))
    # Show the stream's song only once album art was found for it: a found cover means
    # the title is a real song, not a programme name or an advert.
    out["now_playing_needs_art"] = bool(raw.get("now_playing_needs_art", False))

    weather_ids = {w["id"] for w in central.get("weather", [])}
    wid = str(raw.get("weather") or "")
    if wid and wid not in weather_ids:
        if strict:
            raise ValueError(f"unknown weather location {wid!r}")
        wid = ""
    out["weather"] = wid

    feed_ids = {f["id"] for f in central.get("feeds", [])}
    feeds, seen = [], set()
    for f in raw.get("feeds") or []:
        fid = str((f or {}).get("id") or "")
        if fid not in feed_ids:
            if strict:
                raise ValueError(f"unknown feed {fid!r}")
            continue
        if fid in seen:
            continue
        seen.add(fid)
        feeds.append({"id": fid, "count": int(_num("Headline count", f.get("count", 3), 1, MAX_FEED_COUNT))})
    out["feeds"] = feeds
    return out


def station_settings(service: dict, central: dict) -> dict:
    """A service's settings for the engine: invalid settings fall back to the defaults."""
    try:
        return normalize_station(service.get("dls"), central, strict=False)
    except ValueError:
        return dict(STATION_DEFAULTS)


# --------------------------------------------------------------------------
# Sources (run in worker threads)
# --------------------------------------------------------------------------
class _Safe(dict):
    def __missing__(self, key):
        return ""


def _fmt(template: str, **values) -> str:
    return template.format_map(_Safe(values))


def _http_get(url: str, timeout: float, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise ValueError("response too large")
    return body


def fetch_weather(w: dict, timeout: float = 8) -> dict:
    """Current conditions from Open-Meteo (free, no API key)."""
    metric = w["units"] == "metric"
    params = {
        "latitude": w["latitude"],
        "longitude": w["longitude"],
        "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
        "temperature_unit": "celsius" if metric else "fahrenheit",
        "wind_speed_unit": "kmh" if metric else "mph",
    }
    data = json.loads(_http_get(OPEN_METEO_URL + "?" + urllib.parse.urlencode(params), timeout))
    cur = data["current"]
    return {
        "temp": str(round(cur["temperature_2m"])),
        "unit": "C" if metric else "F",
        "conditions": WMO_CODES.get(int(cur["weather_code"]), ""),
        "wind": f"{round(cur['wind_speed_10m'])}{'km/h' if metric else 'mph'}",
        "humidity": str(round(cur["relative_humidity_2m"])),
    }


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_headlines(body: bytes, limit: int = MAX_FEED_COUNT) -> list:
    """Item/entry titles from an RSS or Atom document, first `limit`, de-duplicated."""
    if b"<!entity" in body.lower():  # refuse entity-expansion tricks
        raise ValueError("feed declares XML entities; refusing to parse")
    root = ET.fromstring(body)
    titles, seen = [], set()
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        for child in el:
            if _local(child.tag) == "title" and child.text and child.text.strip():
                t = " ".join(html.unescape(child.text).split())
                if t and t not in seen:
                    seen.add(t)
                    titles.append(t)
                break
        if len(titles) >= limit:
            break
    if not titles:
        raise ValueError("no headlines found in feed")
    return titles


def fetch_headlines(feed: dict, timeout: float = 8) -> list:
    body = _http_get(feed["url"], timeout,
                     {"Accept": "application/rss+xml, application/atom+xml, text/xml, */*"})
    return parse_headlines(body)


# --------------------------------------------------------------------------
# Lines built from source data
# --------------------------------------------------------------------------
def weather_clock_entry(w: dict, weather: dict | None, now: datetime | None = None) -> Entry:
    """Date/time in the location's zone (and the server's as {local_*}), plus weather."""
    now = now or datetime.now(timezone.utc)
    z, loc = now.astimezone(ZoneInfo(w["timezone"])), now.astimezone()

    def hm(d):
        if w.get("hour12"):
            return f"{d.hour % 12 or 12}:{d.minute:02d}{'am' if d.hour < 12 else 'pm'}"
        return f"{d.hour:02d}:{d.minute:02d}"

    values = {
        "date": f"{z:%a} {z.day} {z:%b}", "time": hm(z), "tz": z.tzname() or "",
        "local_date": f"{loc:%a} {loc.day} {loc:%b}", "local_time": hm(loc),
        "local_tz": loc.tzname() or "", "place": w.get("place", ""),
    }
    if weather:
        values.update(weather)
        template = w.get("template") or DEFAULT_WC_TEMPLATE
    else:
        template = w.get("fallback_template") or DEFAULT_WC_FALLBACK  # weather not available
    return Entry(fit_dls(_fmt(template, **values)))


def headline_entries(feed: dict, titles: list, count: int) -> list:
    titles = (titles or [])[:count]
    n = len(titles)
    return [Entry(fit_dls(_fmt(feed.get("prefix", DEFAULT_FEED_PREFIX), n=i + 1, total=n) + t))
            for i, t in enumerate(titles)]


# --------------------------------------------------------------------------
# Scheduling
# --------------------------------------------------------------------------
@dataclass
class RotationState:
    idx: int = 0
    in_toh: bool = False
    last_switch: float = 0.0


def pick_entry(cfg: dict, st: RotationState, now: datetime, mono: float,
               np_entry: Entry | None, slots: list) -> Entry | None:
    """The entry on air now. `slots` are the station's other lines, in rotation order."""
    toh = cfg.get("top_of_hour_text")
    if toh and now.minute * 60 + now.second < cfg.get("top_of_hour_duration", 120):
        st.in_toh = True
        return Entry(toh)
    if st.in_toh:
        # top-of-hour window just ended: resume rotation where we left off
        st.in_toh = False
        st.last_switch = mono

    mode = cfg.get("now_playing", "rotate")
    if mode == "off":
        np_entry = None
    elif np_entry and mode == "priority":
        return np_entry

    all_slots = ([np_entry] if np_entry else []) + list(slots)
    if not all_slots:
        return None
    if len(all_slots) > 1 and mono - st.last_switch >= cfg.get("rotate_interval", 30):
        st.idx = (st.idx + 1) % len(all_slots)
        st.last_switch = mono
    return all_slots[st.idx % len(all_slots)]
