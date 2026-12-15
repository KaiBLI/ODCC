#!/usr/bin/env python3
"""The only writer of every station's /home/odr/pad/radioN/dls.txt.

Each second it picks what every station shows: the top-of-hour line, or the next line in
its rotation of now playing (ICY title in AUTO mode, manual text in MANUAL mode), custom
lines, weather/clock and RSS headlines. Settings: core/dls_rotation.py. Network sources are
fetched in background threads, so a slow stream or feed never holds up the rotation.
"""
import concurrent.futures
import json
import os
import re
import ssl
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, "/home/odr/opendab-control-center")
from core.project import all_services, read_project, service_number  # noqa: E402
from core.audioenc_config import (  # noqa: E402
    DEFAULT_HARVEST_URL, harvest_url, harvested_key, stream_key_url,
)
from core.now_playing import record as record_history  # noqa: E402
from core import album_art  # noqa: E402
from core import timeshift  # noqa: E402
from core import bbc_metadata  # noqa: E402
from core.dls_rotation import (  # noqa: E402
    Entry, RotationState, fetch_headlines, fetch_weather, headline_entries, normalize_central,
    now_playing_entry, pick_entry, station_settings, weather_clock_entry,
)

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
PADROOT = Path("/home/odr/pad")
LOG = APP / "logs/odcc-metadata-engine.log"
STATE = APP / "config/metadata-engine-state.json"

TICK = 1.0             # seconds between rotation checks
POLL_SECONDS = 10      # ICY title poll, and state file refresh
TIMESHIFT_POLL = 2     # a timeshifted station's title comes from a local file: read it often
NP_STALE = 120         # keep the last good ICY title this long while fetches fail
WEATHER_POLL = 600
WEATHER_STALE = 3600   # then the weather line falls back to date/time only
FEED_STALE = 7200      # then a feed's headlines drop out
CONNECT_TIMEOUT = 7
SCAN_SECONDS = 15
MAX_BLOCKS = 20
MAX_METAINT = 2 * 1024 * 1024
MAX_SERVICES = 96

INVALID = {
    "", "-", "--", "unknown", "unknown artist", "unknown title",
    "stream", "radio", "n/a", "none", "null"
}

def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def load_project():
    """[(number, service), ...] for every service in every ensemble; PAD folders are radio{number}."""
    try:
        return [(service_number(s), s) for _, _, s in all_services(read_project(PROJECT))]
    except Exception as e:
        log(f"PROJECT ERROR: {e!r}")
        return []

def source_url(service):
    enc = service.get("encoder") or {}
    return str(enc.get("source_url") or service.get("source_url") or "").strip()

def uses_stream_key(service):
    return bool((service.get("encoder") or {}).get("stream_key"))

def service_name(service, index):
    return str(service.get("name") or service.get("label") or service.get("shortlabel") or f"Radio {index}").strip()

def mode_for(index):
    p = PADROOT / f"radio{index}" / "metadata_mode.txt"
    try:
        v = p.read_text(errors="ignore").strip().upper()
    except Exception:
        v = ""
    return "MANUAL" if v == "MANUAL" else "AUTO"

def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o664)
    os.replace(tmp, path)
    try:
        import pwd
        u = pwd.getpwnam("odr")
        os.chown(path, u.pw_uid, u.pw_gid)
    except Exception:
        pass

def atomic_json(path, obj):
    atomic_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

def clean(value):
    value = (value or "").replace("\x00", "").strip()
    value = re.sub(r"\s+", " ", value)
    value = value.replace(" – ", " - ").replace(" — ", " - ")
    return value

def classify_streamtitle(value):
    value = clean(value)
    if not value or value.lower() in INVALID:
        return {"ok": False, "reason": "empty/invalid StreamTitle"}

    if " - " in value:
        artist, title = [x.strip() for x in value.split(" - ", 1)]
        if artist and title and artist.lower() not in INVALID and title.lower() not in INVALID:
            return {
                "ok": True,
                "kind": "artist_title",
                "artist": artist,
                "title": title,
                "display": f"{artist} - {title}",
            }

    # Free-form programme/radio text is still valid DLS metadata.
    return {
        "ok": True,
        "kind": "radiotext",
        "artist": "",
        "title": value,
        "display": value,
    }

def swap_artist_title(result):
    """For a stream that sends "Title - Artist": the same result with the two swapped."""
    if not result.get("ok") or result.get("kind") != "artist_title":
        return result
    artist, title = result["title"], result["artist"]
    return {**result, "artist": artist, "title": title, "display": f"{artist} - {title}",
            "swapped": True}

def parse_icy_block(raw):
    if not raw:
        return ""
    text = raw.decode("utf-8", errors="ignore").strip("\x00 \r\n\t")
    m = re.search(r"StreamTitle='(.*?)';", text, re.I | re.S)
    if not m:
        m = re.search(r'StreamTitle="(.*?)";', text, re.I | re.S)
    return clean(m.group(1)) if m else ""

def fetch_icy(url):
    req = urllib.request.Request(
        url,
        headers={
            "Icy-MetaData": "1",
            "User-Agent": "OpenDAB-Control-Center/0.37c",
            "Accept": "*/*",
            "Connection": "close",
        },
    )
    ctx = ssl.create_default_context()
    started = time.monotonic()

    with urllib.request.urlopen(req, timeout=CONNECT_TIMEOUT, context=ctx) as r:
        metaint = r.headers.get("icy-metaint")
        if not metaint:
            return {"ok": False, "reason": "no icy-metaint"}

        try:
            metaint = int(metaint)
        except Exception:
            return {"ok": False, "reason": "invalid icy-metaint"}

        if metaint <= 0 or metaint > MAX_METAINT:
            return {"ok": False, "reason": f"invalid metaint {metaint}"}

        empty_blocks = 0

        for block_no in range(1, MAX_BLOCKS + 1):
            if time.monotonic() - started > SCAN_SECONDS:
                break

            audio = r.read(metaint)
            if len(audio) < metaint:
                return {"ok": False, "reason": "stream ended before metadata"}

            lb = r.read(1)
            if not lb:
                return {"ok": False, "reason": "metadata length missing"}

            meta_len = lb[0] * 16
            if meta_len == 0:
                empty_blocks += 1
                continue

            raw = r.read(meta_len)
            stream_title = parse_icy_block(raw)
            if not stream_title:
                continue

            result = classify_streamtitle(stream_title)
            result["block"] = block_no
            result["empty_blocks_before"] = empty_blocks
            result["raw_title"] = stream_title
            return result

        return {
            "ok": False,
            "reason": f"no usable StreamTitle after {MAX_BLOCKS} blocks/{SCAN_SECONDS}s",
            "empty_blocks": empty_blocks,
        }


# --------------------------------------------------------------------------
# Now playing: ICY title (AUTO) or the manual text (MANUAL)
# --------------------------------------------------------------------------
def icy_job(index, name, url, harvest=None, swap=False):
    """Worker: fetch the ICY title and record it in auto_metadata.json. Never raises.

    harvest: for a Bauer stream, where its skey is harvested from (as its encoder does).
    swap: the stream sends "Title - Artist"; swap them before anything uses them."""
    if not url.startswith(("http://", "https://")):
        result = {"ok": False, "reason": "not an HTTP stream"}
    else:
        try:
            result = fetch_icy(stream_key_url(url, harvested_key(harvest)) if harvest else url)
        except Exception as e:
            result = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
    if swap:
        result = swap_artist_title(result)
    return record_result(index, name, url, result)

def timeshift_job(index, name, directory, swap=False):
    """Worker for a timeshifted station: the title of the audio its timeshift player is sending
    now (core/timeshift.py writes now.json), so DLS and album art follow the delayed audio."""
    now = timeshift.read_now_at(directory)
    if now is None:
        result = {"ok": False, "reason": "the timeshift player isn't running"}
    elif not now.get("title"):
        result = {"ok": False, "reason": f"no song title at the playback point ({now.get('mode')})"}
    else:
        result = {**classify_streamtitle(now["title"]), "timeshift": now.get("mode")}
    if swap:
        result = swap_artist_title(result)
    return record_result(index, name, f"timeshift:{directory}", result)

def record_result(index, name, url, result):
    """Write auto_metadata.json (and the history) for a title fetch. Never raises."""
    state = {"index": index, "name": name, "source_url": url, "mode": "AUTO",
             "updated": int(time.time()), **result}
    try:
        atomic_json(PADROOT / f"radio{index}" / "auto_metadata.json", state)
    except Exception as e:
        log(f"radio{index}: cannot write auto_metadata.json: {e!r}")
    if result.get("ok"):
        record_history(index, result.get("artist"), result.get("title"))   # the Now Playing page's history
    return state

def manual_track(index):
    """(artist, title) set by hand; ("", "") for free radio text."""
    try:
        meta = json.loads((PADROOT / f"radio{index}" / "metadata.json").read_text(errors="ignore"))
    except Exception:
        return "", ""
    if str(meta.get("radiotext") or "").strip():
        return "", ""
    return str(meta.get("artist") or ""), str(meta.get("title") or "")

def manual_entry(index, prefix=""):
    """The manual now-playing line. Free radiotext is the operator's whole line: no prefix."""
    try:
        meta = json.loads((PADROOT / f"radio{index}" / "metadata.json").read_text(errors="ignore"))
    except Exception:
        return None
    if str(meta.get("radiotext") or "").strip():
        return now_playing_entry(text=meta["radiotext"])
    return now_playing_entry(meta.get("artist", ""), meta.get("title", ""), prefix=prefix)

# --------------------------------------------------------------------------
# Background sources
# --------------------------------------------------------------------------
class Poller:
    """Runs fn(*args) in the pool every `interval`; poll() never blocks."""

    def __init__(self, key, fn, args, interval, stale_after):
        self.key, self.fn, self.args = key, fn, args
        self.interval, self.stale_after = interval, stale_after
        self.future = None
        self.next_due = 0.0
        self.value = None
        self.fetched_at = float("-inf")
        self.failing = False

    def poll(self, pool, mono):
        """(latest value or None if stale, True if a fetch finished on this call)."""
        finished = False
        if self.future is not None and self.future.done():
            finished = True
            try:
                self.value = self.future.result()
                self.fetched_at = mono
                if self.failing:
                    log(f"{self.key}: source recovered")
                self.failing = False
            except Exception as e:
                if not self.failing:
                    log(f"{self.key}: fetch failed: {e}")
                self.failing = True
                self.next_due = min(self.next_due, mono + 60)  # retry sooner
            self.future = None
        if self.future is None and mono >= self.next_due:
            self.next_due = mono + self.interval
            self.future = pool.submit(self.fn, *self.args)
        return (self.value if mono - self.fetched_at <= self.stale_after else None), finished

class Engine:
    def __init__(self):
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=12, thread_name_prefix="dls")
        self.project_sig = None
        self.items = []            # [(number, service)]
        self.central = {"feeds": [], "weather": []}
        self.pollers = {}          # key -> Poller
        self.rotation = {}         # number -> RotationState
        self.np_good = {}          # number -> (Entry, mono): last good ICY title
        self.icy = {}              # number -> last ICY result, for the state file
        self.on_air = {}           # number -> text on air
        self.harvest = DEFAULT_HARVEST_URL     # where Bauer stream keys come from
        self.np_track = {}         # number -> (artist, title) of the last good ICY title
        self.art_provider = album_art.DEFAULT_PROVIDER
        self.album_art = album_art.Tracker(self.pool, log)
        self.bbc_lines = {}        # number -> DelayLine of BBC now-playing results
        self.bbc_shown = {}        # number -> the BBC result last recorded
        self.last_state = 0.0

    def reload(self):
        try:
            st = PROJECT.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if sig == self.project_sig:
            return
        self.project_sig = sig
        try:
            project = read_project(PROJECT)
        except Exception as e:
            log(f"PROJECT ERROR: {e!r}")
            return
        self.items = [(service_number(s), s) for _, _, s in all_services(project)][:MAX_SERVICES]
        self.harvest = harvest_url(project)
        self.art_provider = album_art.provider(project)
        try:
            self.central = normalize_central(project.get("dls"))
        except ValueError as e:
            log(f"DLS SOURCES ERROR (feeds/weather disabled): {e}")
            self.central = {"feeds": [], "weather": []}

    def poller(self, key, fn, args, interval, stale_after, used):
        used.add(key)
        p = self.pollers.get(key)
        if p is None or p.args != args:
            p = self.pollers[key] = Poller(key, fn, args, interval, stale_after)
        return p

    def now_playing(self, index, service, mode, mono, used, prefix="", swap=False):
        if mode == "MANUAL":
            self.np_good.pop(index, None)
            return manual_entry(index, prefix)
        name, url = service_name(service, index), source_url(service)
        if timeshift.active(service):
            # Titles (from the stream, or BBC now playing) come from the timeshift recorder,
            # stamped with the audio they belong to.
            p = self.poller(f"radio{index} icy", timeshift_job,
                            (index, name, str(timeshift.station_dir(service, index)), bool(swap)),
                            TIMESHIFT_POLL, float("inf"), used)
        elif bbc_metadata.enabled(service):
            return self.bbc_now_playing(index, service, name, mono, used, prefix, swap)
        else:
            p = self.poller(f"radio{index} icy", icy_job,
                            (index, name, url, self.harvest if uses_stream_key(service) else None,
                             bool(swap)),
                            POLL_SECONDS, float("inf"), used)
        result, finished = p.poll(self.pool, mono)
        return self.take_result(index, name, result, finished, mono, prefix)

    def bbc_now_playing(self, index, service, name, mono, used, prefix, swap):
        """BBC metadata workaround: the BBC's now-playing service, each title held back
        bbc_metadata.DELAY_SECONDS so it changes with the stream's audio."""
        sid = bbc_metadata.service_id(service)
        p = self.poller(f"radio{index} bbc", bbc_metadata.fetch_now, (sid,),
                        bbc_metadata.POLL_SECONDS, float("inf"), used)
        raw, finished = p.poll(self.pool, mono)
        line = self.bbc_lines.setdefault(index, bbc_metadata.DelayLine())
        if finished and raw:
            line.push(mono, raw)
        due = line.current(mono)
        result = None
        if due is not None and (finished or due is not self.bbc_shown.get(index)):
            self.bbc_shown[index] = due
            result = record_result(index, name, f"bbc:{sid}", swap_artist_title(due) if swap else due)
            finished = True
        return self.take_result(index, name, result, finished, mono, prefix)

    def take_result(self, index, name, result, finished, mono, prefix):
        """The now-playing entry from the latest title result (kept NP_STALE after the last good one)."""
        if finished and result:
            self.icy[index] = result
            if result.get("ok"):
                entry = now_playing_entry(result.get("artist", ""), result.get("title", ""),
                                          result.get("display", ""), prefix)
                old = self.np_good.get(index, (None, 0))[0]
                if entry and entry != old:
                    log(f"radio{index} {name}: {entry.text}")
                self.np_good[index] = (entry, mono)
                self.np_track[index] = ((result.get("artist", ""), result.get("title", ""))
                                        if result.get("kind") == "artist_title" else ("", ""))
        good = self.np_good.get(index)
        if good and mono - good[1] <= NP_STALE:
            return good[0]
        return None

    def update_album_art(self, index, service, mode, np_entry):
        """Album art follows the song now playing; none while there is no artist and title."""
        if mode == "MANUAL":
            artist, title = manual_track(index)
        elif np_entry is not None:
            artist, title = self.np_track.get(index, ("", ""))
        else:
            artist = title = ""     # the ICY title went stale
        try:
            self.album_art.update(index, album_art.station_settings(service), self.art_provider, artist, title)
        except Exception as e:
            log(f"radio{index}: album art: {e!r}")

    def shared_slots(self, cfg, mono, used):
        slots = []
        for w in self.central["weather"]:
            if w["id"] != cfg["weather"]:
                continue
            p = self.poller(f"weather {w['id']}", fetch_weather, (w,), WEATHER_POLL, WEATHER_STALE, used)
            slots.append(weather_clock_entry(w, p.poll(self.pool, mono)[0]))
        feeds = {f["id"]: f for f in self.central["feeds"]}
        for pick in cfg["feeds"]:
            f = feeds.get(pick["id"])
            if not f:
                continue
            p = self.poller(f"feed {f['id']}", fetch_headlines, (f,), f["poll_interval"],
                            max(FEED_STALE, f["poll_interval"] * 3), used)
            slots.extend(headline_entries(f, p.poll(self.pool, mono)[0], pick["count"]))
        return slots

    def tick(self):
        self.reload()
        mono = time.monotonic()
        now = datetime.now()
        used = set()
        for index, service in self.items:
            if index is None:
                continue
            d = PADROOT / f"radio{index}"
            cfg = station_settings(service, self.central)
            mode = mode_for(index)
            np_entry = self.now_playing(index, service, mode, mono, used, cfg["now_playing_prefix"],
                                        cfg["swap_artist_title"])
            self.update_album_art(index, service, mode, np_entry)
            if cfg["now_playing_needs_art"] and mode != "MANUAL" and not self.album_art.has_art(index):
                np_entry = None     # no cover (yet) for this song: keep it off the DLS
            slots = [Entry(t) for t in cfg["lines"]] + self.shared_slots(cfg, mono, used)
            st = self.rotation.setdefault(index, RotationState(last_switch=mono))
            entry = pick_entry(cfg, st, now, mono, np_entry, slots)
            if entry is None:
                continue  # nothing to show: leave dls.txt as it is
            rendered = entry.render()
            try:
                current = (d / "dls.txt").read_text(encoding="utf-8", errors="replace")
            except OSError:
                current = None
            if current != rendered:
                try:
                    atomic_text(d / "dls.txt", rendered)
                except Exception as e:
                    log(f"radio{index}: cannot write dls.txt: {e!r}")
                    continue
            self.on_air[index] = entry.text

        for k in [k for k in self.pollers if k not in used]:
            del self.pollers[k]
        live = {i for i, _ in self.items}
        self.album_art.forget_except(live)
        for table in (self.rotation, self.np_good, self.icy, self.on_air, self.np_track):
            for k in [k for k in table if k not in live]:
                del table[k]

        if mono - self.last_state >= POLL_SECONDS:
            self.last_state = mono
            self.save_state()

    def save_state(self):
        results = []
        for index, service in self.items:
            mode = mode_for(index)
            base = {"index": index, "name": service_name(service, index), "mode": mode}
            if mode == "MANUAL":
                base.update(ok=True, reason="manual mode")
            else:
                base.update(self.icy.get(index) or {"ok": False, "reason": "not fetched yet"})
            base["on_air"] = self.on_air.get(index, "")
            results.append(base)
        results.sort(key=lambda x: x.get("index") or 999)
        try:
            atomic_json(STATE, {"updated": int(time.time()), "services": results})
        except Exception as e:
            log(f"STATE ERROR: {e!r}")

def main():
    APP.joinpath("logs").mkdir(parents=True, exist_ok=True)
    PADROOT.mkdir(parents=True, exist_ok=True)
    log("ODCC metadata engine started (DLS rotation)")
    engine = Engine()
    while True:
        try:
            engine.tick()
        except Exception as e:
            log(f"ENGINE ERROR: {e!r}")
        time.sleep(TICK)

if __name__ == "__main__":
    main()
