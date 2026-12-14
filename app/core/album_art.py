"""Album art for the song on air, looked up by artist and title, optionally in the slideshow.

Settings (project.json):
  project["pad"]["album_art_provider"]: "itunes" (default), "deezer" or "musicbrainz".
  service["sls"]: {"album_art": bool (look it up), "album_art_slideshow": bool (add it to the
  MOT slideshow; only with album_art)}.

odcc-metadata-engine runs a Tracker: when a station's artist/title changes it takes the old
song's art off air at once (a wrong cover is worse than none), looks the new one up in the
background, and then writes, per station:
  art/album.jpg       the cover, at most 600 px, for the PAD page
  art/album.json      {"status", "artist", "title", "provider", "at", "error"}
  slides/album-art.jpg  the 320x240 slide, only while album_art_slideshow is on

Only the artist and title are sent to the provider. Station art (core/station_art.py) is kept
apart and never touched here.
"""
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import images

PADROOT = Path("/home/odr/pad")

PROVIDERS = {
    "itunes": "iTunes Search",
    "deezer": "Deezer",
    "musicbrainz": "MusicBrainz + Cover Art Archive",
}
DEFAULT_PROVIDER = "itunes"

USER_AGENT = "OpenDAB-Control-Center/0.5 (album art lookup)"
TIMEOUT = 8
MAX_IMAGE = 5 * 1024 * 1024
DISPLAY_SIZE = 600
SLIDE_NAME = "album-art.jpg"

CACHE_SIZE = 100            # songs; a cover and its slide are ~100 kB together
NOT_FOUND_TTL = 6 * 3600     # a song with no cover isn't looked up again for this long
ERROR_TTL = 600              # nor, after a network error, for this long
MUSICBRAINZ_GAP = 1.1        # MusicBrainz allows one request a second


class AlbumArtError(Exception):
    pass


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
def provider(project):
    value = str(((project or {}).get("pad") or {}).get("album_art_provider") or "")
    return value if value in PROVIDERS else DEFAULT_PROVIDER


def station_settings(service):
    sls = (service or {}).get("sls") or {}
    lookup = bool(sls.get("album_art"))
    return {"lookup": lookup, "slideshow": lookup and bool(sls.get("album_art_slideshow"))}


def set_station(service, lookup, slideshow):
    """Store a station's album art switches on its service (in place)."""
    sls = dict(service.get("sls") or {})
    sls["album_art"] = bool(lookup)
    sls["album_art_slideshow"] = bool(lookup) and bool(slideshow)
    service["sls"] = sls


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------
def display_path(number):
    return PADROOT / f"radio{number}" / "art" / "album.jpg"


def state_path(number):
    return PADROOT / f"radio{number}" / "art" / "album.json"


def slide_path(number):
    return PADROOT / f"radio{number}" / "slides" / SLIDE_NAME


def read_state(number):
    try:
        return json.loads(state_path(number).read_text(encoding="utf-8"))
    except Exception:
        return {}


# --------------------------------------------------------------------------
# Lookup
# --------------------------------------------------------------------------
def _norm(text):
    """Lower case, no accents, no "feat." part, letters and digits only."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    text = re.split(r"\s(?:feat\.?|ft\.?|featuring|with|&|x)\s", text.casefold())[0]
    return re.sub(r"[^a-z0-9]", "", text)


def same_artist(wanted, found):
    a, b = _norm(wanted), _norm(found)
    return bool(a and b) and (a in b or b in a)


_mb_lock = threading.Lock()
_mb_last = [0.0]


def _get(url, accept="application/json", limit=MAX_IMAGE):
    try:
        return _get_once(url, accept, limit)
    except urllib.error.HTTPError as e:
        if e.code != 503:
            raise
        time.sleep(2)           # MusicBrainz says 503 when it is busy or we were too quick
        return _get_once(url, accept, limit)


def _get_once(url, accept, limit):
    if "musicbrainz.org" in url:
        with _mb_lock:
            wait = _mb_last[0] + MUSICBRAINZ_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _mb_last[0] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise AlbumArtError("response too large")
    return data


def _json(url):
    return json.loads(_get(url).decode("utf-8", errors="replace"))


def _itunes(artist, title):
    q = urllib.parse.urlencode({"term": f"{artist} {title}", "media": "music", "entity": "song", "limit": 10})
    for r in _json("https://itunes.apple.com/search?" + q).get("results") or []:
        art = r.get("artworkUrl100")
        if art and same_artist(artist, r.get("artistName")):
            return [art.replace("100x100bb", f"{DISPLAY_SIZE}x{DISPLAY_SIZE}bb")]
    return []


def _deezer(artist, title):
    q = urllib.parse.urlencode({"q": f'artist:"{artist}" track:"{title}"', "limit": 10})
    data = _json("https://api.deezer.com/search?" + q)
    if data.get("error"):
        raise AlbumArtError(str((data["error"] or {}).get("message") or data["error"]))
    for r in data.get("data") or []:
        album = r.get("album") or {}
        art = album.get("cover_big") or album.get("cover_medium")
        if art and same_artist(artist, (r.get("artist") or {}).get("name")):
            return [art]
    return []


def _lucene(text):
    return re.sub(r'["\\]', " ", text).strip()


def _musicbrainz(artist, title):
    q = urllib.parse.urlencode({"query": f'artist:"{_lucene(artist)}" AND recording:"{_lucene(title)}"',
                                "fmt": "json", "limit": 10})
    out = []
    for rec in _json("https://musicbrainz.org/ws/2/recording/?" + q).get("recordings") or []:
        credit = " ".join(c.get("name", "") for c in rec.get("artist-credit") or [] if isinstance(c, dict))
        if not same_artist(artist, credit):
            continue
        for rel in rec.get("releases") or []:
            if rel.get("id"):
                out.append(f"https://coverartarchive.org/release/{rel['id']}/front-500")
        if len(out) >= 3:
            break
    return out[:3]


LOOKUPS = {"itunes": _itunes, "deezer": _deezer, "musicbrainz": _musicbrainz}


def find_cover(provider_name, artist, title):
    """The cover's image bytes, or None if the provider has none. Raises on network errors."""
    failure = None
    for url in LOOKUPS[provider_name](artist, title):
        try:
            return _get(url, accept="image/*")
        except urllib.error.HTTPError as e:
            if e.code != 404:   # 404: this release has no front cover (Cover Art Archive)
                failure = e
        except OSError as e:
            failure = e         # try the next release before giving up
    if failure is not None:
        raise failure
    return None


# --------------------------------------------------------------------------
# The engine's side
# --------------------------------------------------------------------------
def track_key(artist, title):
    artist, title = str(artist or "").strip(), str(title or "").strip()
    if not artist or not title:
        return None             # free-form text: nothing to look a cover up by
    return (artist.casefold(), title.casefold())


class _Station:
    def __init__(self):
        # (provider, artist, title) of the song the art is for. Starts as no song at all, so
        # the first update clears whatever an earlier run of the engine left behind.
        self.key = "start"
        self.artist = self.title = ""
        self.future = None
        self.slide = None       # the slide's bytes, while there is a cover
        self.status = ""        # the album.json status of this song's lookup


class Tracker:
    """Keeps every station's album art in step with its song. Call update() each tick."""

    def __init__(self, pool, log=lambda msg: None, lookup=None):
        self.pool, self.log = pool, log
        self.lookup = lookup or find_cover
        self.stations = {}
        self.cache = {}         # (provider, artist, title) -> (display, slide, status, at)

    def update(self, number, settings, provider_name, artist, title):
        st = self.stations.get(number)
        if not settings["lookup"]:
            if st is not None or state_path(number).exists():
                self.clear(number)
            return
        if st is None:
            st = self.stations[number] = _Station()
        song = track_key(artist, title)
        key = (provider_name, *song) if song else None
        if key != st.key:
            self._new_song(number, st, key, artist, title, provider_name)
        if st.future is not None and st.future.done():
            self._finished(number, st)
        self._sync_slide(number, st, settings["slideshow"])

    def _new_song(self, number, st, key, artist, title, provider_name):
        st.key, st.future, st.slide = key, None, None
        st.artist, st.title = artist or "", title or ""
        images.remove(slide_path(number))        # the old song's cover leaves the air now
        images.remove(display_path(number))
        if key is None:
            self._state(number, "no_track", artist, title, provider_name)
            return
        hit = self.cache.get(key)
        if hit and time.time() - hit[3] < (ERROR_TTL if hit[2] == "error" else NOT_FOUND_TTL):
            self._store(number, st, *hit[:3], artist, title, provider_name)
            return
        self._state(number, "looking", artist, title, provider_name)
        st.future = self.pool.submit(self._job, key, artist, title, provider_name)

    def _job(self, key, artist, title, provider_name):
        """Worker: (display bytes, slide bytes, status, error). Never raises."""
        try:
            raw = self.lookup(provider_name, artist, title)
            if raw is None:
                return None, None, "not_found", ""
            display = images.convert(raw, DISPLAY_SIZE, DISPLAY_SIZE, "jpeg")
            slide = images.convert(raw, images.SLIDE_W, images.SLIDE_H, "jpeg", letterbox=True)
            return display, slide, "found", ""
        except Exception as e:
            return None, None, "error", f"{type(e).__name__}: {e}"

    def _finished(self, number, st):
        key = st.key
        try:
            display, slide, status, error = st.future.result()
        except Exception as e:
            display, slide, status, error = None, None, "error", repr(e)
        st.future = None
        self.cache[key] = (display, slide, status, time.time())
        while len(self.cache) > CACHE_SIZE:
            self.cache.pop(next(iter(self.cache)))
        provider_name = key[0]
        if status == "error":
            self.log(f"radio{number}: album art lookup failed ({PROVIDERS[provider_name]}): {error}")
        self._store(number, st, display, slide, status, st.artist, st.title, provider_name, error)

    def _store(self, number, st, display, slide, status, artist, title, provider_name, error=""):
        st.slide = slide
        if display:
            images.write_file(display_path(number), display)
        self._state(number, status, artist, title, provider_name, error)

    def _sync_slide(self, number, st, wanted):
        path = slide_path(number)
        if wanted and st.slide:
            if not path.exists():
                images.write_file(path, st.slide)
        elif path.exists():
            images.remove(path)

    def has_art(self, number):
        """True when a cover was found for the song the station is playing now."""
        st = self.stations.get(number)
        return st is not None and st.key not in (None, "start") and st.status == "found"

    def _state(self, number, status, artist, title, provider_name, error=""):
        st = self.stations.get(number)
        if st is not None:
            st.status = status
        state = {"status": status, "artist": artist or "", "title": title or "",
                 "provider": provider_name, "at": int(time.time())}
        if error:
            state["error"] = error
        images.write_file(state_path(number), json.dumps(state, ensure_ascii=False) + "\n")

    def clear(self, number):
        """Album art switched off (or the station gone): remove its files."""
        self.stations.pop(number, None)
        for path in (slide_path(number), display_path(number), state_path(number)):
            images.remove(path)

    def forget_except(self, numbers):
        for n in [n for n in self.stations if n not in numbers]:
            self.clear(n)
