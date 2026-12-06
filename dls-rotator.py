#!/usr/bin/env python3
"""
dls-rotator - rotate DAB DLS text for ODR-PadEnc station files.

Layout it expects:
    <root>/<multiplex>/<station-file>

Each station file looks like:
    ##### parameters { #####
    DL_PLUS=1
    DL_PLUS_TAG=4 5 14
    DL_PLUS_TAG=1 23 7
    ##### parameters } #####
    The DLS text line

What it does:
  * Polls <root> for multiplex folders and station files.
  * Any station not yet in the config file is appended to it, seeded with the
    text (and DL+ tags) currently in the file. Existing config is never
    rewritten, so your edits and comments are safe.
  * Rotates each station through its configured lines at a set interval.
  * Optionally shows a special line for N seconds at the top of every hour.
  * Optionally fetches a "Now Playing" line from a web URL (JSON, regex, plain
    text, or an Icecast/Shoutcast stream's in-band title) and adds it to the
    rotation, with DL+ artist/title tags.
  * Adds shared lines to many stations at once: a weather + date/time line
    (Open-Meteo) and the top headlines from an RSS/Atom feed.
  * Reloads the config automatically whenever it changes.
"""

import argparse
import html
import json
import logging
import re
import signal
import string
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # pip install tomli

log = logging.getLogger("dls-rotator")

OPEN_MARK = "##### parameters {"
CLOSE_MARK = "##### parameters }"
SKIP_SUFFIXES = (".swp", ".swx", ".tmp", ".bak", ".orig", "~")
DLS_MAX = 128
MAX_BODY = 1_000_000
DLP_ITEM_TITLE = 1   # DL Plus content types
DLP_ITEM_ARTIST = 4
# Splits an ICY StreamTitle like "Artist - Title" into {artist} and {title}
ICY_DEFAULT_PATTERN = r"^(?P<artist>.+?)\s+-\s+(?P<title>.+)$"
DEFAULT_WC_TEMPLATE = "{date} {time} {tz} / {local_time} {local_tz} | {temp}{unit} {conditions}"
DEFAULT_WC_FALLBACK = "{date} {time} {tz} / {local_time} {local_tz}"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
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

DEFAULT_CONFIG = """\
# dls-rotator configuration
#
# Stations are discovered automatically and appended below. Edit freely:
# add more entries to `lines`, set intervals, enable top-of-hour text.
# Changes are picked up within a few seconds; no restart needed.

[service]
poll_interval = 5          # seconds between scans for new stations
atomic_write = false       # true = write temp file + rename (see README note)

[defaults]
rotate_interval = 30       # seconds each line stays on air
top_of_hour_text = ""      # empty = disabled
top_of_hour_duration = 120 # seconds the top-of-hour line is shown from :00

# A line is either a plain string, or a table with DL Plus tags:
#   "Now on Radio 1"
#   { text = "Michael Jackson - Thriller", dl_plus_tags = ["4 0 14", "1 18 7"] }
# Tags are "type start length-1" (type 4 = artist, 1 = title), start counted
# from 0 in the text. Rotated lines only get tags if you list them.
#
# NOW PLAYING from a web source - add a sub-table under a station, e.g.:
#
#   [stations."digital-one/classic-fm".now_playing]
#   url           = "https://example.com/nowplaying.json"
#   format        = "json"                       # json | regex | text
#   fields        = { artist = "now.artist", title = "now.title" }  # json paths
#   # pattern     = '"artist":"(?P<artist>[^"]+)","title":"(?P<title>[^"]+)"'  # regex
#   template      = "Now playing: {artist} - {title}"
#   mode          = "rotate"      # rotate = one more slot in the rotation
#                                 # priority = always on air while available
#   poll_interval = 20            # seconds (minimum 5)
#   stale_after   = 120           # drop the line if no good fetch for this long
#   # For an Icecast/Shoutcast stream's in-band title (format = "icy"):
#   #   url = "https://media-ice.musicradio.com/ClassicFMMP3"
#   #   format = "icy"     # splits "Artist - Title" by default; override with pattern
#   #   {text} is always the whole StreamTitle, e.g. template = "Now playing: {text}"
#   # require     = "data.0.offset.now_playing"  # json only: skip unless this path is
#   #                                            # true/non-empty (a path or a list of paths)
#   # ignore_pattern = "(?i)jingle|advert"   # skip text matching this regex
#   # headers = { Authorization = "Bearer xxxx" }
#
# SHARED LINES added to many stations (weather + clock, RSS headlines). Add as many
# [[shared]] blocks as you like, e.g. one for US stations and one for UK stations:
#
#   [[shared]]
#   name    = "us"
#   include = ["*"]                 # patterns on "multiplex/station"
#   exclude = []                    # e.g. ["bbc-national/*", "digital-one/*"]
#
#   [shared.weather_clock]          # one line: date/time + current weather
#   latitude  = 47.61
#   longitude = -122.33
#   timezone  = "America/Los_Angeles"  # shown as {date} {time} {tz}; server time is {local_*}
#   units     = "imperial"          # or "metric"
#   hour12    = false
#   # template = "{date} {time} {tz} / {local_time} {local_tz} | {temp}{unit} {conditions}"
#   # other fields: {wind} {humidity} {place}; {local_date}
#
#   [shared.headlines]              # top N titles from an RSS or Atom feed
#   url   = "https://feeds.npr.org/1001/rss.xml"
#   count = 5
#   prefix = "News: "               # {n} = item number, {total} = how many
#
# Each shared line becomes one more slot in every matching station's rotation.
# Lines are trimmed to 128 characters. If a source is down its lines drop out.
#
# DL+ artist/title tags are generated automatically from {artist} / {title}.
# If any field used in the template is empty, the line is skipped.
"""


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    text: str
    tags: tuple = ()

    def render(self) -> str:
        if self.tags:
            head = ["##### parameters { #####", "DL_PLUS=1"]
            head += [f"DL_PLUS_TAG={t}" for t in self.tags]
            head.append("##### parameters } #####")
            return "\n".join(head + [self.text]) + "\n"
        return self.text + "\n"


@dataclass
class NPCfg:
    url: str
    fmt: str = "json"
    fields: dict = field(default_factory=dict)
    pattern: str = ""
    template: str = "Now playing: {artist} - {title}"
    mode: str = "rotate"
    poll_interval: float = 20.0
    timeout: float = 5.0
    stale_after: float = 80.0
    ignore: str = ""
    headers: dict = field(default_factory=dict)
    require: list = field(default_factory=list)  # json paths that must be truthy


@dataclass
class WeatherClockCfg:
    latitude: float
    longitude: float
    zone: ZoneInfo
    place: str = ""
    units: str = "imperial"
    hour12: bool = False
    template: str = DEFAULT_WC_TEMPLATE
    fallback_template: str = DEFAULT_WC_FALLBACK
    api_url: str = OPEN_METEO_URL
    poll_interval: float = 600.0
    stale_after: float = 3600.0
    timeout: float = 8.0


@dataclass
class HeadlinesCfg:
    url: str
    count: int = 5
    prefix: str = "News: "
    poll_interval: float = 600.0
    stale_after: float = 7200.0
    timeout: float = 8.0


@dataclass
class SharedBlock:
    name: str
    include: list
    exclude: list
    weather: WeatherClockCfg | None = None
    headlines: HeadlinesCfg | None = None

    def matches(self, key: str) -> bool:
        return any(fnmatchcase(key, p) for p in self.include) and not any(
            fnmatchcase(key, p) for p in self.exclude
        )


@dataclass
class StationCfg:
    key: str
    enabled: bool
    rotate_interval: float
    entries: list
    toh: Entry | None
    toh_duration: float
    np: NPCfg | None = None


@dataclass
class Config:
    poll_interval: float = 5.0
    atomic_write: bool = False
    stations: dict = field(default_factory=dict)
    shared: list = field(default_factory=list)


@dataclass
class State:
    idx: int = 0
    mode: str = "rot"
    last_switch: float = 0.0
    last_rendered: str | None = None
    warned_missing: bool = False


@dataclass
class NPState:
    future: Future | None = None
    next_due: float = 0.0
    entry: Entry | None = None
    fetched_at: float = float("-inf")
    failing: bool = False


# --------------------------------------------------------------------------
# Station files
# --------------------------------------------------------------------------
def parse_dls_file(path: Path):
    """Return (text, [tags]) from a station file, or None if unreadable."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        log.warning("cannot read %s: %s", path, e)
        return None

    tags, in_params = [], False
    for line in lines:
        s = line.strip()
        if s.startswith(OPEN_MARK):
            in_params = True
            continue
        if s.startswith(CLOSE_MARK):
            in_params = False
            continue
        if in_params:
            if s.startswith("DL_PLUS_TAG="):
                tags.append(s.split("=", 1)[1].strip())
            continue
        if not s or s.startswith("#"):
            continue
        return line.rstrip("\r"), tags
    return "", tags


def write_station(path: Path, content: str, atomic: bool):
    if atomic:
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)  # single write keeps the partial-read window tiny


def discover(root: Path) -> dict:
    found = {}
    if not root.is_dir():
        return found
    for mux in sorted(root.iterdir()):
        if not mux.is_dir() or mux.name.startswith("."):
            continue
        for f in sorted(mux.iterdir()):
            if (
                f.is_file()
                and not f.name.startswith(".")
                and not f.name.endswith(SKIP_SUFFIXES)
            ):
                found[f"{mux.name}/{f.name}"] = f
    return found


# --------------------------------------------------------------------------
# Now Playing (web source)
# --------------------------------------------------------------------------
def _dig(obj, path: str):
    """Follow a dotted path through dicts/lists; None if anything is missing."""
    try:
        for part in path.split("."):
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
        return obj
    except (KeyError, IndexError, ValueError, TypeError):
        return None


def _truthy(v) -> bool:
    """JSON-friendly truthiness: missing, false, 0, '' and 'false'/'0' are False."""
    if isinstance(v, str):
        return v.strip().lower() not in ("", "false", "0", "no", "null")
    return bool(v)


def build_np_entry(np: NPCfg, fields: dict) -> Entry | None:
    """Apply the template, computing DL+ artist/title tag positions."""
    out, tags, pos = [], [], 0
    for literal, name, _spec, _conv in string.Formatter().parse(np.template):
        out.append(literal)
        pos += len(literal)
        if name is None:
            continue
        val = fields.get(name, "")
        if not val:
            return None  # a field we need is empty (e.g. between tracks)
        if name == "artist":
            tags.append((DLP_ITEM_ARTIST, pos, len(val)))
        elif name == "title":
            tags.append((DLP_ITEM_TITLE, pos, len(val)))
        out.append(val)
        pos += len(val)

    text = "".join(out)
    if not text.strip():
        return None
    if np.ignore and re.search(np.ignore, text):
        return None
    if len(text) > DLS_MAX:
        log.warning("now playing text is %d chars, truncating to %d", len(text), DLS_MAX)
        text = text[:DLS_MAX]
        tags = [t for t in tags if t[1] + t[2] <= DLS_MAX]
    # DL+ stores length as (characters - 1)
    return Entry(text, tuple(f"{t} {s} {n - 1}" for t, s, n in tags))


def _read_exact(r, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = r.read(n - len(buf))
        if not chunk:
            raise EOFError("stream ended early")
        buf += chunk
    return buf


def read_icy_title(np: NPCfg) -> str:
    """Connect to an Icecast/Shoutcast stream and return its current StreamTitle.

    Sends 'Icy-MetaData: 1', skips `icy-metaint` bytes of audio, then reads the
    metadata block. Reconnects each poll, so it only downloads ~metaint bytes.
    """
    req = urllib.request.Request(
        np.url,
        headers={"User-Agent": "dls-rotator/1.0", "Icy-MetaData": "1", **np.headers},
    )
    with urllib.request.urlopen(req, timeout=np.timeout) as r:
        try:
            metaint = int(r.headers.get("icy-metaint", ""))
        except ValueError:
            raise ValueError("stream did not send icy-metaint (no in-band metadata)")
        if not 0 < metaint <= 262144:
            raise ValueError(f"unusable icy-metaint {metaint}")
        for _ in range(3):  # an empty block means "unchanged"; try a couple more
            _read_exact(r, metaint)
            length = _read_exact(r, 1)[0] * 16
            if not length:
                continue
            block = _read_exact(r, length).rstrip(b"\0")
            try:
                text = block.decode("utf-8")
            except UnicodeDecodeError:
                text = block.decode("latin-1")
            m = re.search(r"StreamTitle='(.*?)';", text, re.S) or re.search(
                r"StreamTitle='(.*)", text, re.S
            )
            return m.group(1) if m else ""
    return ""


def fetch_np(np: NPCfg) -> Entry | None:
    """Runs in a worker thread. Raises on network/parse failure."""
    if np.fmt == "icy":
        title = read_icy_title(np)
        fields = {"text": title}
        m = re.search(np.pattern, title) if title else None
        if m:
            fields.update(m.groupdict())
    else:
        req = urllib.request.Request(
            np.url, headers={"User-Agent": "dls-rotator/1.0", **np.headers}
        )
        with urllib.request.urlopen(req, timeout=np.timeout) as r:
            charset = r.headers.get_content_charset() or "utf-8"
            body = r.read(MAX_BODY).decode(charset, "replace")

        if np.fmt == "json":
            data = json.loads(body)
            if not all(_truthy(_dig(data, p)) for p in np.require):
                return None  # e.g. BBC offset.now_playing is false: nothing on air
            fields = {name: _dig(data, path) for name, path in np.fields.items()}
        elif np.fmt == "regex":
            m = re.search(np.pattern, body, re.S)
            fields = m.groupdict() if m else {}
        else:
            fields = {"text": body}

    clean = {k: " ".join(str(v).split()) if v is not None else "" for k, v in fields.items()}
    return build_np_entry(np, clean)


def service_np(key: str, sc: StationCfg, ns: NPState, pool, mono: float) -> Entry | None:
    """Collect finished fetches, start new ones, return the usable entry."""
    np = sc.np
    if ns.future is not None and ns.future.done():
        try:
            entry = ns.future.result()
            if ns.failing:
                log.info("%s: now-playing source recovered", key)
            ns.failing = False
            ns.fetched_at = mono
            if entry != ns.entry:
                log.info("%s: now playing -> %r", key, entry.text if entry else None)
            ns.entry = entry
        except Exception as e:
            if not ns.failing:
                log.warning("%s: now-playing fetch failed: %s", key, e)
            ns.failing = True
        ns.future = None

    if ns.future is None and mono >= ns.next_due:
        ns.next_due = mono + np.poll_interval
        ns.future = pool.submit(fetch_np, np)

    if ns.entry and mono - ns.fetched_at <= np.stale_after:
        return ns.entry
    return None


# --------------------------------------------------------------------------
# Shared blocks: lines added to many stations (weather/clock, RSS headlines)
# --------------------------------------------------------------------------
class _Safe(dict):
    def __missing__(self, key):
        return ""


def _fmt(template: str, **values) -> str:
    return template.format_map(_Safe(values))


def fit_dls(text: str, limit: int = DLS_MAX) -> str:
    """Collapse whitespace and trim to the DLS limit on a word boundary."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 3].rstrip()
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "..."


def _http_get(url: str, timeout: float, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": "dls-rotator/1.0", **(headers or {})}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise ValueError("response too large")
    return body


class Poller:
    """Background fetcher with caching; poll() never blocks the main loop."""

    def __init__(self, cfg, fn, interval: float, stale_after: float):
        self.cfg, self.fn = cfg, fn
        self.interval, self.stale_after = interval, stale_after
        self.future = None
        self.next_due = 0.0
        self.value = None
        self.fetched_at = float("-inf")
        self.failing = False

    def poll(self, name: str, pool, mono: float):
        if self.future is not None and self.future.done():
            try:
                self.value = self.future.result()
                self.fetched_at = mono
                if self.failing:
                    log.info("%s: source recovered", name)
                self.failing = False
            except Exception as e:
                if not self.failing:
                    log.warning("%s: fetch failed: %s", name, e)
                self.failing = True
                self.next_due = min(self.next_due, mono + 60)  # retry sooner
            self.future = None
        if self.future is None and mono >= self.next_due:
            self.next_due = mono + self.interval
            self.future = pool.submit(self.fn, self.cfg)
        return self.value if mono - self.fetched_at <= self.stale_after else None


def fetch_weather(w: WeatherClockCfg) -> dict:
    """Current conditions from Open-Meteo (free, no API key). Runs in a worker."""
    metric = w.units == "metric"
    params = {
        "latitude": w.latitude,
        "longitude": w.longitude,
        "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
        "temperature_unit": "celsius" if metric else "fahrenheit",
        "wind_speed_unit": "kmh" if metric else "mph",
    }
    sep = "&" if "?" in w.api_url else "?"
    data = json.loads(_http_get(w.api_url + sep + urllib.parse.urlencode(params), w.timeout))
    cur = data["current"]
    wind_unit = "km/h" if metric else "mph"
    return {
        "temp": str(round(cur["temperature_2m"])),
        "unit": "C" if metric else "F",
        "conditions": WMO_CODES.get(int(cur["weather_code"]), ""),
        "wind": f"{round(cur['wind_speed_10m'])}{wind_unit}",
        "humidity": str(round(cur["relative_humidity_2m"])),
        "place": w.place,
    }


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def fetch_headlines(h: HeadlinesCfg) -> list:
    """Top N titles from an RSS or Atom feed, as ready-to-show entries."""
    body = _http_get(
        h.url, h.timeout,
        {"Accept": "application/rss+xml, application/atom+xml, text/xml, */*"},
    )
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
        if len(titles) >= h.count:
            break
    if not titles:
        raise ValueError("no headlines found in feed")
    n = len(titles)
    return [
        Entry(fit_dls(_fmt(h.prefix, n=i + 1, total=n) + t)) for i, t in enumerate(titles)
    ]


def render_weather_clock(w: WeatherClockCfg, weather: dict | None) -> Entry:
    """Date/time in the configured zone and the server's zone, plus weather."""
    now = datetime.now(timezone.utc)
    z, loc = now.astimezone(w.zone), now.astimezone()

    def hm(d: datetime) -> str:
        if w.hour12:
            return f"{d.hour % 12 or 12}:{d.minute:02d}{'am' if d.hour < 12 else 'pm'}"
        return f"{d.hour:02d}:{d.minute:02d}"

    values = {
        "date": f"{z:%a} {z.day} {z:%b}", "time": hm(z), "tz": z.tzname() or "",
        "local_date": f"{loc:%a} {loc.day} {loc:%b}", "local_time": hm(loc),
        "local_tz": loc.tzname() or "",
    }
    if weather:
        values.update(weather)
        template = w.template
    else:
        template = w.fallback_template  # weather source down or not fetched yet
    return Entry(fit_dls(_fmt(template, **values)))


def shared_entries(i: int, blk: SharedBlock, pollers: dict, used: set,
                   pool, mono: float) -> list:
    out = []
    if blk.weather:
        k = f"shared[{blk.name}] weather"
        used.add(k)
        w = blk.weather
        p = pollers.get(k)
        if p is None or p.cfg != w:
            p = pollers[k] = Poller(w, fetch_weather, w.poll_interval, w.stale_after)
        out.append(render_weather_clock(w, p.poll(k, pool, mono)))
    if blk.headlines:
        k = f"shared[{blk.name}] headlines"
        used.add(k)
        h = blk.headlines
        p = pollers.get(k)
        if p is None or p.cfg != h:
            p = pollers[k] = Poller(h, fetch_headlines, h.poll_interval, h.stale_after)
        out.extend(p.poll(k, pool, mono) or [])
    return out


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
def parse_entry(v) -> Entry:
    if isinstance(v, str):
        return Entry(v)
    if isinstance(v, dict) and "text" in v:
        return Entry(str(v["text"]), tuple(str(t) for t in v.get("dl_plus_tags", [])))
    raise ValueError(f"bad line entry: {v!r}")


def parse_np(key: str, n: dict | None) -> NPCfg | None:
    if not n:
        return None
    url = str(n.get("url", ""))
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"{key}: now_playing.url must be http(s)")
    fmt = str(n.get("format", "json")).lower()
    if fmt not in ("json", "regex", "text", "icy"):
        raise ValueError(f"{key}: now_playing.format must be json, regex, text or icy")
    mode = str(n.get("mode", "rotate")).lower()
    if mode not in ("rotate", "priority"):
        raise ValueError(f"{key}: now_playing.mode must be rotate or priority")
    fields = dict(n.get("fields", {}))
    pattern = str(n.get("pattern", ICY_DEFAULT_PATTERN if fmt == "icy" else ""))
    if fmt == "json" and not fields:
        raise ValueError(f"{key}: now_playing.fields is required for json")
    if fmt == "regex" and not pattern:
        raise ValueError(f"{key}: now_playing.pattern is required for regex")
    if pattern:
        re.compile(pattern)
    ignore = str(n.get("ignore_pattern", ""))
    if ignore:
        re.compile(ignore)
    require = n.get("require", [])
    require = [require] if isinstance(require, str) else [str(p) for p in require]
    if require and fmt != "json":
        raise ValueError(f"{key}: now_playing.require only works with format = json")
    poll = max(5.0, float(n.get("poll_interval", 20)))
    template = str(
        n.get("template", "Now playing: {text}" if fmt == "text" else "Now playing: {artist} - {title}")
    )
    return NPCfg(
        url=url, fmt=fmt, fields=fields, pattern=pattern, template=template,
        mode=mode, poll_interval=poll, timeout=float(n.get("timeout", 5)),
        stale_after=float(n.get("stale_after", poll * 4)), ignore=ignore,
        headers={str(k): str(v) for k, v in dict(n.get("headers", {})).items()},
        require=require,
    )


def _check_template(where: str, t: str):
    try:
        _fmt(t, n=1, total=1)
    except Exception as e:
        raise ValueError(f"{where}: bad template {t!r}: {e}")


def _check_http(where: str, url: str):
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"{where}: url must be http(s)")


def parse_shared(i: int, b: dict) -> SharedBlock:
    name = str(b.get("name", f"block{i + 1}"))
    where = f"shared '{name}'"
    as_list = lambda v: [v] if isinstance(v, str) else [str(x) for x in v]
    blk = SharedBlock(
        name=name,
        include=as_list(b.get("include", ["*"])),
        exclude=as_list(b.get("exclude", [])),
    )

    w = b.get("weather_clock")
    if w:
        for req in ("latitude", "longitude"):
            if req not in w:
                raise ValueError(f"{where}: weather_clock.{req} is required")
        lat, lon = float(w["latitude"]), float(w["longitude"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError(f"{where}: latitude/longitude out of range")
        units = str(w.get("units", "imperial")).lower()
        if units not in ("imperial", "metric"):
            raise ValueError(f"{where}: weather_clock.units must be imperial or metric")
        tzname = str(w.get("timezone", "America/Los_Angeles"))
        try:
            zone = ZoneInfo(tzname)
        except Exception:
            raise ValueError(f"{where}: unknown timezone {tzname!r} (is tzdata installed?)")
        api_url = str(w.get("api_url", OPEN_METEO_URL))
        _check_http(where, api_url)
        template = str(w.get("template", DEFAULT_WC_TEMPLATE))
        fallback = str(w.get("fallback_template", DEFAULT_WC_FALLBACK))
        _check_template(where, template)
        _check_template(where, fallback)
        poll = max(60.0, float(w.get("poll_interval", 600)))
        blk.weather = WeatherClockCfg(
            latitude=lat, longitude=lon, zone=zone, place=str(w.get("place", "")),
            units=units, hour12=bool(w.get("hour12", False)),
            template=template, fallback_template=fallback, api_url=api_url,
            poll_interval=poll, stale_after=float(w.get("stale_after", max(3600.0, poll * 3))),
            timeout=float(w.get("timeout", 8)),
        )

    h = b.get("headlines")
    if h:
        url = str(h.get("url", ""))
        _check_http(where, url)
        prefix = str(h.get("prefix", "News: "))
        _check_template(where, prefix)
        poll = max(60.0, float(h.get("poll_interval", 600)))
        blk.headlines = HeadlinesCfg(
            url=url, count=max(1, min(20, int(h.get("count", 5)))), prefix=prefix,
            poll_interval=poll, stale_after=float(h.get("stale_after", max(7200.0, poll * 3))),
            timeout=float(h.get("timeout", 8)),
        )
    return blk


def load_config(path: Path) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    svc = raw.get("service", {})
    d = raw.get("defaults", {})
    cfg = Config(
        poll_interval=float(svc.get("poll_interval", 5)),
        atomic_write=bool(svc.get("atomic_write", False)),
    )

    for key, s in raw.get("stations", {}).items():
        entries = [parse_entry(v) for v in s.get("lines", [])]
        toh_text = s.get("top_of_hour_text", d.get("top_of_hour_text", ""))
        toh_tags = s.get("top_of_hour_dl_plus_tags", d.get("top_of_hour_dl_plus_tags", []))
        toh = Entry(toh_text, tuple(toh_tags)) if toh_text else None
        sc = StationCfg(
            key=key,
            enabled=bool(s.get("enabled", True)),
            rotate_interval=max(1.0, float(s.get("rotate_interval", d.get("rotate_interval", 30)))),
            entries=entries,
            toh=toh,
            toh_duration=float(s.get("top_of_hour_duration", d.get("top_of_hour_duration", 120))),
            np=parse_np(key, s.get("now_playing")),
        )
        for e in entries + ([toh] if toh else []):
            if len(e.text) > DLS_MAX:
                log.warning("%s: line is %d chars (DLS max %d): %.40s...",
                            key, len(e.text), DLS_MAX, e.text)
        cfg.stations[key] = sc
    cfg.shared = [parse_shared(i, b) for i, b in enumerate(raw.get("shared", []))]
    return cfg


def station_block(key: str, text: str, tags: list) -> str:
    q = lambda s: json.dumps(s, ensure_ascii=False)
    out = [
        "",
        f"[stations.{q(key)}]",
        "enabled = true",
        "# rotate_interval = 30",
        '# top_of_hour_text = "Top of the hour text"',
        "# top_of_hour_duration = 120",
        "lines = [",
    ]
    if tags:
        tag_list = ", ".join(q(t) for t in tags)
        out.append(f"  {{ text = {q(text)}, dl_plus_tags = [{tag_list}] }},")
    else:
        out.append(f"  {q(text)},")
    out.append("]")
    return "\n".join(out) + "\n"


def append_new_stations(config_path: Path, known: set, found: dict) -> int:
    blocks = []
    for key, path in found.items():
        if key in known:
            continue
        parsed = parse_dls_file(path)
        if parsed is None:
            continue
        text, tags = parsed
        blocks.append(station_block(key, text, tags))
        log.info("discovered %s (current text: %r)", key, text)
    if blocks:
        with open(config_path, "a", encoding="utf-8") as f:
            f.write("".join(blocks))
    return len(blocks)


# --------------------------------------------------------------------------
# Scheduling
# --------------------------------------------------------------------------
def pick_entry(sc: StationCfg, st: State, now: datetime, mono: float,
               np_entry: Entry | None = None, extra=()) -> Entry | None:
    secs_into_hour = now.minute * 60 + now.second
    if sc.toh and secs_into_hour < sc.toh_duration:
        st.mode = "toh"
        return sc.toh

    if st.mode == "toh":
        # top-of-hour window just ended: resume rotation where we left off
        st.mode = "rot"
        st.last_switch = mono

    if np_entry and sc.np and sc.np.mode == "priority":
        return np_entry

    slots = sc.entries + ([np_entry] if np_entry else []) + list(extra)
    if not slots:
        return None
    if len(slots) > 1 and mono - st.last_switch >= sc.rotate_interval:
        st.idx = (st.idx + 1) % len(slots)
        st.last_switch = mono
    return slots[st.idx % len(slots)]


def run(root: Path, config_path: Path):
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(DEFAULT_CONFIG, encoding="utf-8")
        log.info("created %s", config_path)

    cfg = load_config(config_path)  # fail loudly on first load
    cfg_mtime = config_path.stat().st_mtime_ns
    cfg_ok = True
    states: dict[str, State] = {}
    np_states: dict[str, NPState] = {}
    pollers: dict[str, Poller] = {}
    pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="np")
    last_poll = 0.0

    while not stop.is_set():
        mono = time.monotonic()

        # Hot-reload config
        try:
            m = config_path.stat().st_mtime_ns
            if m != cfg_mtime:
                cfg = load_config(config_path)
                cfg_mtime, cfg_ok = m, True
                log.info("config reloaded (%d stations)", len(cfg.stations))
        except Exception as e:
            cfg_mtime = config_path.stat().st_mtime_ns if config_path.exists() else cfg_mtime
            cfg_ok = False
            log.error("config error, keeping previous settings: %s", e)

        # Discover new stations (only when config parsed cleanly)
        if cfg_ok and mono - last_poll >= cfg.poll_interval:
            last_poll = mono
            if append_new_stations(config_path, set(cfg.stations), discover(root)):
                try:
                    cfg = load_config(config_path)
                    cfg_mtime = config_path.stat().st_mtime_ns
                except Exception as e:
                    cfg_ok = False
                    log.error("config error after append: %s", e)

        # Shared lines (weather/clock, headlines), computed once per tick
        used: set = set()
        blocks = [
            (b, shared_entries(i, b, pollers, used, pool, mono))
            for i, b in enumerate(cfg.shared)
        ]
        for k in [k for k in pollers if k not in used]:
            del pollers[k]

        # Drive each station
        now = datetime.now()
        for key, sc in cfg.stations.items():
            if not sc.enabled:
                continue
            path = root / key
            st = states.setdefault(key, State(last_switch=mono))

            np_entry = None
            if sc.np:
                ns = np_states.setdefault(key, NPState())
                np_entry = service_np(key, sc, ns, pool, mono)
            else:
                np_states.pop(key, None)

            if not path.is_file():
                if not st.warned_missing:
                    log.warning("%s: file missing, skipping", key)
                    st.warned_missing = True
                continue
            st.warned_missing = False

            extra = [e for b, ents in blocks if b.matches(key) for e in ents]
            entry = pick_entry(sc, st, now, mono, np_entry, extra)
            if entry is None:
                continue
            rendered = entry.render()
            if rendered == st.last_rendered:
                continue
            try:
                current = path.read_text(encoding="utf-8", errors="replace")
                if current != rendered:
                    write_station(path, rendered, cfg.atomic_write)
                    log.info("%s -> %r", key, rendered.splitlines()[-1])
                st.last_rendered = rendered
            except OSError as e:
                log.error("%s: write failed: %s", key, e)

        stop.wait(1.0)

    pool.shutdown(wait=False, cancel_futures=True)
    log.info("stopped")


def main():
    home = Path.home()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=home / "padenc-conf" / "dls-text")
    ap.add_argument("--config", type=Path, default=home / "padenc-conf" / "dls-rotator.toml")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        run(a.root.expanduser(), a.config.expanduser())
    except Exception as e:
        log.error("fatal: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
