"""Timeshift: record a station's stream to disk and broadcast it hours later.

One process per station (scripts/odcc_timeshift.py, supervisor program odcc-timeshift-radioN)
runs a Recorder and a Player:

  Recorder  pulls the station's source (an ICY/Icecast/SHOUTcast stream, or HLS such as the
            BBC's, with the Bauer stream key when that is on) and saves the audio as it comes,
            without re-encoding, in ~10 second chunk files named by their time:
              <buffer_dir>/radioN/<start ms>-<duration ms>.mp3|.aac
            HLS (MPEG-TS) is unwrapped to plain AAC (ADTS) frames first. Song titles (ICY
            StreamTitle) go to titles.jsonl with the time they came in.
  Player    serves one stream on http://127.0.0.1:<19000+N>/ that the station's encoder reads
            instead of the source. It plays live (a few seconds behind the recorder) until the
            recording covers the delay, then cuts over to the recording from <delay> ago: at
            once, or at the next top of the hour. The encoder never restarts.

The timeshift keeps to the delay set. Where the recording has a gap (the source dropped, the
recorder reconnected), playback fills it with live audio and goes back to the recording at the
delay as soon as there is some again. An HLS reconnect leaves no gap: the recorder carries on
from the last segment it saved, while the playlist still has the next one.

Only an outage of the process itself (down for more than RESTART_SECONDS, such as a reboot) is a
break: it is noted in breaks.json, and the player plays live until the recording since then
covers the delay again. A quick restart resumes the timeshift at once.

The delay can change while it runs: a shorter delay jumps forward, a longer one keeps playing
until the recording has grown enough and then jumps back (again at once or at the top of the
hour). The player writes what it
plays (and the song title for that moment) to now.json, which the metadata engine reads, so DLS,
DL+ and album art follow the delayed audio, and status.json for the encoder page.
"""
import bisect
import json
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

DEFAULT_ROOT = Path("/home/odr/timeshift")
PORT_BASE = 19000
CHUNK_SECONDS = 10.0        # length of one chunk file
BRIDGE_SECONDS = 15.0       # a recording gap up to this long (a reconnect) doesn't break it
MARGIN_SECONDS = 3600.0     # kept beyond the delay, so a top-of-the-hour switch can wait
TOLERANCE_SECONDS = 60.0    # playback this close to the delay counts as on time
RESTART_SECONDS = 60.0      # the process down longer than this (a reboot) is a break
MIN_FREE_BYTES = 2 * 1024 ** 3
MIN_DELAY_MINUTES = 1
MAX_DELAY_MINUTES = 72 * 60
SWITCH_MODES = ("top_of_hour", "immediate")
LIVE_LAG = 8.0              # live playback this far behind the recorder (covers HLS segments)
LIVE_KEEP = 60.0            # seconds of live frames held in memory
LEAD = 1.0                  # seconds sent ahead of real time
STALE_STATUS = 20.0         # status.json older than this: the process isn't running
USER_AGENT = "OpenDAB-Control-Center/0.5"
AUDIO_EXT = ("mp3", "aac")


# --------------------------------------------------------------------------
# Settings (service["timeshift"])
# --------------------------------------------------------------------------
def settings(service):
    ts = (service or {}).get("timeshift") or {}
    try:
        minutes = int(ts.get("delay_minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    switch = ts.get("switch") if ts.get("switch") in SWITCH_MODES else "top_of_hour"
    return {"enabled": bool(ts.get("enabled")), "delay_minutes": minutes, "switch": switch,
            "buffer_dir": str(ts.get("buffer_dir") or "").strip()}


def normalize(enabled, hours, minutes, switch, buffer_dir):
    """Validated settings from the encoder form. Raises ValueError."""
    def number(v, what):
        v = str(v if v is not None else "").strip()
        if not v:
            return 0
        if not v.isdigit():
            raise ValueError(f"Timeshift {what} must be a whole number")
        return int(v)
    total = number(hours, "hours") * 60 + number(minutes, "minutes")
    if enabled and not MIN_DELAY_MINUTES <= total <= MAX_DELAY_MINUTES:
        raise ValueError(f"Timeshift delay must be between {MIN_DELAY_MINUTES} minute and "
                         f"{MAX_DELAY_MINUTES // 60} hours")
    if switch not in SWITCH_MODES:
        raise ValueError("Timeshift switching must be top of the hour or immediate")
    buffer_dir = str(buffer_dir or "").strip()
    if buffer_dir and (not buffer_dir.startswith("/") or ".." in Path(buffer_dir).parts):
        raise ValueError("Timeshift buffer folder must be an absolute path, such as /home/odr/timeshift")
    return {"enabled": bool(enabled), "delay_minutes": total, "switch": switch, "buffer_dir": buffer_dir}


def source_url(service):
    enc = (service or {}).get("encoder") or {}
    return str(enc.get("source_url") or (service or {}).get("source_url") or "").strip()


def active(service):
    """True when this service's encoder should read the timeshift player."""
    s = settings(service)
    return (s["enabled"] and s["delay_minutes"] >= MIN_DELAY_MINUTES
            and not ((service or {}).get("encoder") or {}).get("external")
            and source_url(service).lower().startswith(("http://", "https://")))


def station_dir(service, number):
    return Path(settings(service)["buffer_dir"] or DEFAULT_ROOT) / f"radio{number}"


def port(number):
    return PORT_BASE + int(number)


def player_url(number):
    return f"http://127.0.0.1:{port(number)}/radio{number}"


def program_name(number):
    return f"odcc-timeshift-radio{number}"


# --------------------------------------------------------------------------
# Audio frames: MPEG audio (MP3/MP2) and AAC in ADTS
# --------------------------------------------------------------------------
_MP3_KBPS = {
    (1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_MP3_KBPS[(2, 3)] = _MP3_KBPS[(2, 2)]
_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
_ADTS_RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)


def parse_header(h):
    """(kind, frame length, seconds, signature) for a frame header (7+ bytes), or None."""
    if len(h) < 7 or h[0] != 0xFF or (h[1] & 0xE0) != 0xE0:
        return None
    if (h[1] & 0xF6) == 0xF0:                               # ADTS: 12-bit sync, layer 00
        sf = (h[2] >> 2) & 0x0F
        if sf >= len(_ADTS_RATES):
            return None
        length = ((h[3] & 0x03) << 11) | (h[4] << 3) | (h[5] >> 5)
        if length < 7:
            return None
        blocks = (h[6] & 0x03) + 1
        return "aac", length, 1024 * blocks / _ADTS_RATES[sf], ("aac", h[2] >> 2)
    ver, layer_bits = (h[1] >> 3) & 3, (h[1] >> 1) & 3
    if ver == 1 or layer_bits == 0:
        return None
    bi, si, pad = h[2] >> 4, (h[2] >> 2) & 3, (h[2] >> 1) & 1
    if bi in (0, 15) or si == 3:
        return None
    layer, v, rate = 4 - layer_bits, 1 if ver == 3 else 2, _MP3_RATES[ver][si]
    bps = _MP3_KBPS[(v, layer)][bi] * 1000
    if layer == 1:
        length, samples = (12 * bps // rate + pad) * 4, 384
    elif layer == 2:
        length, samples = 144 * bps // rate + pad, 1152
    else:
        length, samples = (144 if v == 1 else 72) * bps // rate + pad, (1152 if v == 1 else 576)
    return "mp3", length, samples / rate, ("mp3", ver, layer, si)


class FrameParser:
    """Splits a byte stream into whole audio frames: feed(bytes) -> [(frame, seconds)].

    A frame counts once the next one's header follows it, so the stream locks on the right
    sync words; ID3 tags (HLS packed audio) are skipped."""

    def __init__(self):
        self.buf = bytearray()
        self.sig = None
        self.skipped = 0

    @property
    def kind(self):
        return self.sig[0] if self.sig else None

    def feed(self, data):
        b = self.buf
        b += data
        out, p = [], 0
        while len(b) - p >= 10:
            if b[p:p + 3] == b"ID3":
                size = ((b[p + 6] & 0x7F) << 21) | ((b[p + 7] & 0x7F) << 14) | ((b[p + 8] & 0x7F) << 7) | (b[p + 9] & 0x7F)
                total = 10 + size + (10 if b[p + 5] & 0x10 else 0)
                if len(b) - p < total:
                    break
                p += total
                continue
            info = parse_header(b[p:p + 7])
            if info is None or (self.sig is not None and info[3] != self.sig):
                p += 1
                self._skip()
                continue
            _, length, secs, sig = info
            if len(b) - p < length + 7:
                break
            nxt = parse_header(b[p + length:p + length + 7])
            if nxt is None or nxt[3] != sig:
                p += 1
                self._skip()
                continue
            self.sig, self.skipped = sig, 0
            out.append((bytes(b[p:p + length]), secs))
            p += length
        del b[:p]
        if len(b) > 1 << 20:
            b.clear()
        return out

    def _skip(self):
        self.skipped += 1
        if self.skipped > 65536:        # lost: the stream changed format, lock on anew
            self.sig, self.skipped = None, 0


class TSDemux:
    """The audio elementary stream from MPEG-TS packets (HLS segments): feed(bytes) -> bytes."""

    def __init__(self):
        self.buf = bytearray()
        self.pid = None

    def feed(self, data):
        b = self.buf
        b += data
        out, p = bytearray(), 0
        while len(b) - p >= 188:
            if b[p] != 0x47:
                p += 1
                continue
            pkt = b[p:p + 188]
            p += 188
            pid, pusi, afc = ((pkt[1] & 0x1F) << 8) | pkt[2], pkt[1] & 0x40, (pkt[3] >> 4) & 3
            if not afc & 1:
                continue
            off = 4 + (1 + pkt[4] if afc & 2 else 0)
            if off >= 188:
                continue
            pl = pkt[off:]
            if pusi and len(pl) >= 9 and pl[:3] == b"\x00\x00\x01":
                if self.pid is None and 0xC0 <= pl[3] <= 0xDF:      # the first audio stream
                    self.pid = pid
                if pid == self.pid:
                    out += pl[9 + pl[8]:]
            elif pid == self.pid:
                out += pl
        del b[:p]
        return bytes(out)


def looks_like_ts(data):
    return len(data) >= 377 and data[0] == 0x47 and data[188] == 0x47


def parse_playlist(text, base):
    """An HLS playlist: {"variants": [(bandwidth, url)], "segments": [(seq, url, seconds)],
    "target": seconds, "endlist": bool}. Raises ValueError for encrypted HLS."""
    variants, segments = [], []
    seq, target, dur, bw, endlist = 0, 6.0, None, None, False
    for line in (x.strip() for x in text.splitlines()):
        if not line:
            continue
        if line.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"BANDWIDTH=(\d+)", line)
            bw = int(m.group(1)) if m else 0
        elif line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            seq = int(line.split(":", 1)[1])
        elif line.startswith("#EXT-X-TARGETDURATION:"):
            target = float(line.split(":", 1)[1])
        elif line.startswith("#EXTINF:"):
            try:
                dur = float(line[8:].split(",")[0])
            except ValueError:
                dur = None
        elif line.startswith("#EXT-X-KEY") and "METHOD=NONE" not in line:
            raise ValueError("encrypted HLS is not supported")
        elif line.startswith("#EXT-X-ENDLIST"):
            endlist = True
        elif not line.startswith("#"):
            url = urllib.parse.urljoin(base, line)
            if bw is not None:
                variants.append((bw, url))
                bw = None
            else:
                segments.append((seq, url, dur or target))
                seq += 1
                dur = None
    return {"variants": variants, "segments": segments, "target": target, "endlist": endlist}


# --------------------------------------------------------------------------
# Chunks on disk
# --------------------------------------------------------------------------
_CHUNK_RE = re.compile(r"^(\d+)-(\d+)\.(mp3|aac)$")


@dataclass
class Chunk:
    start: float
    dur: float
    size: int
    path: Path

    @property
    def end(self):
        return self.start + self.dur


def chunk_name(start, dur, kind):
    return f"{int(round(start * 1000))}-{int(round(dur * 1000))}.{kind}"


def scan_chunks(directory):
    out = []
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return out
    for e in entries:
        m = _CHUNK_RE.match(e.name)
        if m:
            try:
                size = e.stat().st_size
            except OSError:
                continue
            out.append(Chunk(int(m.group(1)) / 1000, int(m.group(2)) / 1000, size, Path(e.path)))
    out.sort(key=lambda c: c.start)
    return out


def runs(chunks, bridge=BRIDGE_SECONDS):
    """[[start, end], ...]: the recording's unbroken stretches (gaps up to bridge are joined)."""
    out = []
    for c in chunks:
        if out and c.start - out[-1][1] <= bridge:
            out[-1][1] = max(out[-1][1], c.end)
        else:
            out.append([c.start, c.end])
    return out


def coverage_start(chunks, now, breaks=()):
    """Start of the recording that reaches the present, from the last break (a reboot, see
    Store.breaks) on; gaps from reconnects don't count, playback fills them with live audio.
    None if it isn't recording now."""
    if not chunks or chunks[-1].end < now - (CHUNK_SECONDS + BRIDGE_SECONDS + 5):
        return None
    start = chunks[0].start
    last = max((b for b in breaks if b <= now), default=None)
    if last is not None and last > start:
        starts = [c.start for c in chunks]
        i = bisect.bisect_left(starts, last - 1)
        if i >= len(chunks):
            return None
        start = chunks[i].start
    return start


def ready(chunks, now, delay, breaks=()):
    """True when the recording since the last break covers the last `delay` seconds."""
    start = coverage_start(chunks, now, breaks)
    return start is not None and start <= now - delay


def next_top_of_hour(now):
    local = datetime.fromtimestamp(now).astimezone()
    return (local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp()


def _atomic_json(path, obj):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class Store:
    """The chunk files and song titles of one station, plus its last minute of live frames."""

    def __init__(self, directory, clock=time.time, min_free=MIN_FREE_BYTES):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        for p in self.dir.glob("*.part"):
            p.unlink(missing_ok=True)         # a chunk cut short by a restart
        self.clock, self.min_free = clock, min_free
        self.lock = threading.RLock()
        self.chunks = scan_chunks(self.dir)
        self.titles = self._load_titles()
        self.breaks = self._load_breaks()
        self.exact = False                    # continue the timeline exactly (HLS caught up)
        if self.chunks and clock() - self.chunks[-1].end > RESTART_SECONDS:
            # The process was down (a reboot): the recording must grow again from here.
            self.breaks.append(clock())
            self._save_breaks()
        self.cur = None                       # [file, start, seconds, bytes, kind, path]
        self.next_start = None                # where the next chunk continues; None = new session
        self.kind = None
        self.disk_low = False
        self.head = self.chunks[-1].end if self.chunks else None
        self.live = deque()                   # (index, frame, seconds)
        self.live_first = 0                   # index of live[0]
        self.live_secs = 0.0
        self.live_cond = threading.Condition(self.lock)
        self.frames_in = 0

    def _load_breaks(self):
        try:
            return sorted(float(b) for b in json.loads((self.dir / "breaks.json").read_text()))
        except (OSError, ValueError, TypeError):
            return []

    def _save_breaks(self):
        try:
            _atomic_json(self.dir / "breaks.json", self.breaks)
        except OSError:
            pass

    # -- writing ----------------------------------------------------------
    def begin_session(self):
        """A new connection: the timeline restarts at the time its first frame comes in."""
        with self.lock:
            self._close()
            self.next_start = None
            self.exact = False

    def pause(self):
        """The connection dropped: close the chunk being written. If the next connection carries
        on with the very next audio (HLS), it continues the timeline exactly; otherwise it calls
        begin_session()."""
        with self.lock:
            self._close()
            self.exact = self.next_start is not None

    def add_frame(self, frame, secs, kind):
        with self.lock:
            now = self.clock()
            self.kind = kind
            self.frames_in += 1
            self.live.append((self.live_first + len(self.live), frame, secs))
            self.live_secs += secs
            while self.live_secs > LIVE_KEEP and len(self.live) > 1:
                self.live_secs -= self.live.popleft()[2]
                self.live_first += 1
            self.live_cond.notify_all()
            if self.cur is not None and self.cur[4] != kind:
                self._close()
                self.next_start = None
            if self.cur is None and not self._open(now, kind):
                self.head = now
                return
            f = self.cur
            f[0].write(frame)
            f[2] += secs
            f[3] += len(frame)
            self.head = f[1] + f[2]
            if self.exact and self.head >= now - 10:
                self.exact = False            # the missed segments are in: back to normal
            if f[2] >= CHUNK_SECONDS:
                self._close()

    def _open(self, now, kind):
        last = self.chunks[-1].end if self.chunks else None
        ns = self.next_start
        if ns is None:
            # A new connection: its audio starts now (or where the last ended, after a quick
            # reconnect while the stream ran ahead of the clock). A long break shows as a gap.
            start = max(now, last or 0)
        elif now - ns > 10 and not self.exact:
            # Same connection, but the audio fell behind the clock (the source stalled or runs
            # slow): catch up in steps short enough not to count as a break.
            start = ns + min(now - ns - 5, BRIDGE_SECONDS - 1)
        else:
            start = ns
        try:
            self.disk_low = shutil.disk_usage(self.dir).free < self.min_free
        except OSError:
            self.disk_low = False
        if self.disk_low:
            self.next_start = None
            return False
        path = self.dir / (chunk_name(start, 0, kind) + ".part")
        self.cur = [open(path, "wb"), start, 0.0, 0, kind, path]
        return True

    def _close(self):
        f, self.cur = self.cur, None
        if f is None:
            return
        f[0].close()
        if f[3] == 0:
            f[5].unlink(missing_ok=True)
            return
        final = self.dir / chunk_name(f[1], f[2], f[4])
        os.replace(f[5], final)
        self.chunks.append(Chunk(f[1], f[2], f[3], final))
        self.next_start = f[1] + f[2]

    def add_title(self, text, ahead=0.0):
        """A song title from now on in the audio, or `ahead` seconds on (for a title reported
        before its audio reaches the recorder, as BBC now playing is)."""
        text = " ".join(str(text or "").split())
        with self.lock:
            if self.titles and self.titles[-1][1] == text:
                return
            t = (self.head if self.head is not None else self.clock()) + ahead
            if self.titles and t < self.titles[-1][0]:
                t = self.titles[-1][0]
            self.titles.append((t, text))
            try:
                with open(self.dir / "titles.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"t": round(t, 3), "title": text}, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def _load_titles(self):
        out = []
        try:
            for line in (self.dir / "titles.jsonl").read_text(encoding="utf-8").splitlines():
                try:
                    d = json.loads(line)
                    out.append((float(d["t"]), str(d.get("title") or "")))
                except (ValueError, KeyError, TypeError):
                    continue
        except OSError:
            pass
        out.sort(key=lambda x: x[0])
        return out

    def prune(self, keep_from):
        """Delete chunks that end before keep_from, and older titles."""
        with self.lock:
            while self.chunks and self.chunks[0].end < keep_from:
                self.chunks.pop(0).path.unlink(missing_ok=True)
            first = self.chunks[0].start if self.chunks else keep_from
            if self.breaks and self.breaks[0] < first - 1:
                self.breaks = [b for b in self.breaks if b >= first - 1]
                self._save_breaks()
            old = bisect.bisect_left([t for t, _ in self.titles], keep_from) - 1
            if old > 0:
                self.titles = self.titles[old:]
                try:
                    _atomic_json_lines(self.dir / "titles.jsonl", self.titles)
                except OSError:
                    pass

    def close(self):
        with self.lock:
            self._close()

    # -- reading ----------------------------------------------------------
    def snapshot(self):
        with self.lock:
            return list(self.chunks)

    def chunk_at(self, t):
        """The chunk playing at time t (or the next one, if t falls in a short gap)."""
        with self.lock:
            starts = [c.start for c in self.chunks]
            i = bisect.bisect_right(starts, t) - 1
            if i >= 0 and self.chunks[i].end > t:
                return self.chunks[i]
            if i + 1 < len(self.chunks) and self.chunks[i + 1].start - t <= BRIDGE_SECONDS:
                return self.chunks[i + 1]
            return None

    def next_after(self, chunk):
        with self.lock:
            starts = [c.start for c in self.chunks]
            i = bisect.bisect_right(starts, chunk.start)
            return self.chunks[i] if i < len(self.chunks) else None

    def title_at(self, t):
        with self.lock:
            i = bisect.bisect_right([x for x, _ in self.titles], t) - 1
            return self.titles[i][1] if i >= 0 else ""

    def total_bytes(self):
        with self.lock:
            return sum(c.size for c in self.chunks) + (self.cur[3] if self.cur else 0)


def _atomic_json_lines(path, titles):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(json.dumps({"t": round(t, 3), "title": x}, ensure_ascii=False) + "\n"
                           for t, x in titles), encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------
# Player
# --------------------------------------------------------------------------
class Player:
    """Plays one station: live from the recorder, or the recording from `delay` ago.

    step() is called every few tens of milliseconds; it sends what real time allows to every
    connected client (the encoder) and decides switches at chunk boundaries, so a cut always
    falls between whole frames."""

    def __init__(self, store, config, clock=time.time, mono=time.monotonic, resume=False, log=print):
        self.store, self.config, self.clock, self.mono, self.log = store, config, clock, mono, log
        self.mode = "live"
        self.resume = resume                  # was timeshifted before a quick restart: no waiting
        self.chunk, self.fh, self.offset = None, None, 0
        self.live_pos = None
        self.pending, self.pending_reason = None, ""
        self.reason = "starting: playing live"
        self.t_ref, self.sent = mono(), 0.0
        self.clients, self.clients_lock = [], threading.Lock()
        self.history = deque()                # (seconds, bytes): the last few seconds sent
        self.history_secs = 0.0
        self.waiting_since = None
        self.decided_at = float("-inf")
        self.fill_since = None
        if resume:
            # A quick restart: carry on with the timeshift, live until the recording at the
            # delay point is there.
            self._fill("the timeshift restarted")

    # -- clients ----------------------------------------------------------
    def subscribe(self, q):
        with self.clients_lock:
            for _, data in list(self.history):
                q.put_nowait(data)
            self.clients.append(q)

    def unsubscribe(self, q):
        with self.clients_lock:
            if q in self.clients:
                self.clients.remove(q)

    def _emit(self, data, secs):
        with self.clients_lock:
            self.history.append((secs, data))
            self.history_secs += secs
            while self.history_secs > 3 and len(self.history) > 1:
                self.history_secs -= self.history.popleft()[0]
            for q in list(self.clients):
                try:
                    q.put_nowait(data)
                except Exception:                 # a client that stopped reading
                    self.clients.remove(q)
        self.sent += secs

    # -- position ---------------------------------------------------------
    def delay_target(self):
        return self.config()["delay_minutes"] * 60

    def position(self):
        """Time of the audio being sent now."""
        if self.mode == "timeshift" and self.chunk is not None:
            c = self.chunk
            return c.start + (self.offset / c.size * c.dur if c.size else 0)
        with self.store.lock:
            if self.live_pos is None or self.store.head is None:
                return self.store.head
            back = sum(s for i, _, s in self.store.live if i >= self.live_pos)
            return self.store.head - back

    def delay_now(self):
        p = self.position()
        return None if p is None or self.mode != "timeshift" else self.clock() - p

    # -- one step ---------------------------------------------------------
    def step(self):
        elapsed = self.mono() - self.t_ref
        if elapsed + LEAD - self.sent > 3:       # starved (no data came): don't burst to catch up
            self.sent = elapsed + LEAD - 0.5
        budget = elapsed + LEAD
        if self.mode in ("live", "fill") and self.mono() - self.decided_at >= 1:
            self.decided_at = self.mono()
            self._decide_live() if self.mode == "live" else self._decide_fill()
        guard = 0
        while self.sent < budget and guard < 200:
            guard += 1
            if self.mode in ("live", "fill"):
                if not self._send_live():
                    break
            elif not self._send_file(budget):
                break

    def _send_live(self):
        st = self.store
        with st.lock:
            if not st.live:
                return False
            last = st.live_first + len(st.live) - 1
            if self.live_pos is None or self.live_pos < st.live_first or \
                    sum(s for i, _, s in st.live if i >= self.live_pos) > LIVE_LAG + 20:
                # (re)join LIVE_LAG behind the newest frame
                back, pos = 0.0, last
                for i, _, s in reversed(st.live):
                    back += s
                    pos = i
                    if back >= LIVE_LAG:
                        break
                self.live_pos = pos
            if self.live_pos > last:
                return False
            _, frame, secs = st.live[self.live_pos - st.live_first]
        self.live_pos += 1
        self._emit(frame, secs)
        return True

    def _send_file(self, budget):
        c = self.chunk
        if self.fh is None:
            try:
                self.fh = open(c.path, "rb")
                self.fh.seek(self.offset)
            except OSError:
                self._fill("the recording at the playback point is gone")
                return True
        rate = c.size / c.dur if c.dur else 16000
        want = max(1, min(c.size - self.offset, int((budget - self.sent) * rate) + 1, 32768))
        data = self.fh.read(want)
        if data:
            self.offset += len(data)
            self._emit(data, len(data) / rate)
        if not data or self.offset >= c.size:
            self.fh.close()
            self.fh = None
            return self._chunk_done()
        return True

    # -- decisions --------------------------------------------------------
    def _schedule(self, reason):
        """True when a switch for `reason` may happen now (immediately, or the top of the hour came)."""
        now = self.clock()
        if self.pending is None or self.pending_reason != reason:
            immediate = self.config()["switch"] == "immediate" or self.resume
            self.pending = now if immediate else next_top_of_hour(now)
            self.pending_reason = reason
        return now >= self.pending

    def _clear_pending(self):
        self.pending, self.pending_reason = None, ""

    def _decide_live(self):
        now, delay = self.clock(), self.delay_target()
        chunks = self.store.snapshot()
        if delay > 0 and ready(chunks, now, delay, self.store.breaks):
            if self._schedule("start the timeshift"):
                self.log(f"timeshift: switched to the recording from {delay / 3600:.2f} h ago")
                target = self.store.chunk_at(now - delay)
                if target is not None:
                    self._play(target, "timeshift running")
                else:
                    self._fill("a gap in the recording at the delay point")
        else:
            self._clear_pending()
            start = coverage_start(chunks, now, self.store.breaks)
            self.reason = ("recording, building up the delay" if start is not None
                           else "waiting for the recording")

    def _decide_fill(self):
        """Filling a gap with live audio: back to the recording at the delay once it's there."""
        now, delay = self.clock(), self.delay_target()
        target = self.store.chunk_at(now - delay)
        # Back at the start of the chunk the delay point is in, so the delay stays as set.
        if target is not None and target.start <= now - delay + 1:
            gap = now - (self.fill_since or now)
            self.log(f"timeshift: back on the recording after {gap:.0f} s of live")
            self._play(target, "timeshift running")

    def _fill(self, why):
        """A gap in the recording at the playback point: play live meanwhile, keeping the delay."""
        self.log(f"timeshift: {why}; filling with live audio")
        if self.fh:
            self.fh.close()
        self.mode, self.chunk, self.fh, self.offset, self.live_pos = "fill", None, None, 0, None
        self.reason = f"timeshift running; live while the recording has a gap ({why})"
        self.fill_since = self.clock()
        self.waiting_since = None
        self._clear_pending()

    def _chunk_done(self):
        """At the end of a chunk: carry on, jump, or go live. Returns False to wait for data."""
        now, delay, cur = self.clock(), self.delay_target(), self.chunk
        nxt = self.store.next_after(cur)
        if nxt is None:
            head = self.store.head or 0
            if self.waiting_since is None:
                self.waiting_since = now
            if head - cur.end > BRIDGE_SECONDS or now - self.waiting_since > BRIDGE_SECONDS + CHUNK_SECONDS:
                self._fill("no recording after the playback point")
                return True
            self.offset = cur.size          # stay at the end; try again on the next step
            return False
        self.waiting_since = None
        if nxt.start - cur.end > BRIDGE_SECONDS:
            self._fill(f"a {nxt.start - cur.end:.0f} s gap in the recording")
            return True
        cur_delay = now - nxt.start
        jump = None
        if delay < cur_delay - TOLERANCE_SECONDS:
            if self.store.chunk_at(now - delay) is not None and self._schedule("shorten the delay"):
                jump = "delay shortened"
        elif delay > cur_delay + TOLERANCE_SECONDS:
            if ready(self.store.snapshot(), now, delay, self.store.breaks):
                if self._schedule("lengthen the delay"):
                    jump = "delay lengthened"
            else:
                self._clear_pending()
                self.reason = "timeshift running; building up the longer delay"
        else:
            self._clear_pending()
            self.reason = "timeshift running"
        if jump:
            target = self.store.chunk_at(now - delay)
            if target is not None:
                self.log(f"timeshift: {jump}, now {delay / 3600:.2f} h")
                self._play(target, "timeshift running")
                return True
        self._play(nxt, self.reason, keep_pending=True)
        return True

    def _play(self, chunk, reason, keep_pending=False):
        self.mode, self.chunk, self.offset, self.fh = "timeshift", chunk, 0, None
        self.reason, self.resume = reason, False
        if not keep_pending:
            self._clear_pending()

    # -- reports ----------------------------------------------------------
    def now_playing(self):
        p = self.position()
        title = self.store.title_at(p) if p is not None else ""
        return {"mode": self.mode, "title": title, "position": p, "updated": self.clock()}

    def status(self, recorder=None):
        now = self.clock()
        chunks = self.store.snapshot()
        try:
            free = shutil.disk_usage(self.store.dir).free
        except OSError:
            free = None
        cfg = self.config()
        start = coverage_start(chunks, now, self.store.breaks)
        delay = self.delay_target()
        with self.clients_lock:
            clients = len(self.clients)
        return {
            "updated": now, "pid": os.getpid(), "dir": self.store.dir.as_posix(),
            "mode": self.mode, "reason": self.reason,
            "delay_target": delay, "delay_now": self.delay_now(), "switch": cfg["switch"],
            "position": self.position(), "head": self.store.head,
            "oldest": chunks[0].start if chunks else None,
            "runs": runs(chunks), "covered_since": start, "breaks": list(self.store.breaks),
            "ready_at": (start + delay) if start is not None else None,
            "pending_switch": self.pending, "pending_reason": self.pending_reason,
            "bytes": self.store.total_bytes(), "chunks": len(chunks), "disk_free": free,
            "disk_low": self.store.disk_low, "codec": self.store.kind, "clients": clients,
            "title": self.now_playing()["title"],
            "recorder": recorder.report() if recorder else None,
        }


def retention_start(player, now):
    """Keep the delay (or the delay being played, if longer) plus the margin."""
    keep = max(player.delay_target(), player.delay_now() or 0) + MARGIN_SECONDS
    start = now - keep
    p = player.position()
    if player.mode == "timeshift" and p is not None:
        start = min(start, p - CHUNK_SECONDS)
    return start


# --------------------------------------------------------------------------
# Recorder
# --------------------------------------------------------------------------
class Recorder(threading.Thread):
    """Keeps a connection to the source and feeds the store. url_fn() gives the URL to open
    (with a fresh Bauer stream key, when that is on) at each connect."""

    def __init__(self, store, url_fn, log=print, opener=None):
        super().__init__(daemon=True, name="recorder")
        self.store, self.url_fn, self.log = store, url_fn, log
        self.hls_last = None              # the last HLS segment saved, kept across reconnects
        self.open = opener or self._urlopen
        self.stop = threading.Event()
        self.state, self.message, self.source_kind = "starting", "", None
        self.since = None
        self.bytes_in = 0

    def report(self):
        return {"state": self.state, "message": self.message, "kind": self.source_kind,
                "since": self.since, "codec": self.store.kind}

    @staticmethod
    def _urlopen(url, headers=None, timeout=15):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
        return urllib.request.urlopen(req, timeout=timeout)

    def run(self):
        backoff = 2
        while not self.stop.is_set():
            try:
                self.state, self.message = "connecting", ""
                url = self.url_fn()
                self._pump(url)
                self.message = "the source closed the connection"
            except Exception as e:
                self.message = f"{type(e).__name__}: {e}"
            self.store.pause()
            if self.stop.is_set():
                break
            if self.state == "recording":
                backoff = 2
            self.state = "reconnecting"
            self.log(f"recorder: {self.message}; reconnecting in {backoff}s")
            self.stop.wait(backoff)
            backoff = min(backoff * 2, 30)

    def _pump(self, url):
        r = self.open(url, {"Icy-MetaData": "1"})
        try:
            ctype = (r.headers.get("Content-Type") or "").lower()
            path = urllib.parse.urlparse(url).path.lower()
            if "mpegurl" in ctype or path.endswith(".m3u8"):
                text = r.read(1 << 20).decode("utf-8", errors="replace")
                r.close()
                self._hls(r.geturl() if hasattr(r, "geturl") else url, text)
            else:
                self._icy(r)
        finally:
            try:
                r.close()
            except Exception:
                pass

    def _frames(self, parser, demux, data):
        if demux is not None:
            data = demux.feed(data)
        for frame, secs in parser.feed(data):
            self.store.add_frame(frame, secs, parser.kind)
            if self.state != "recording":
                self.state, self.since, self.message = "recording", time.time(), ""

    def _icy(self, r):
        self.source_kind = "icy"
        metaint = int(r.headers.get("icy-metaint") or 0)
        parser, demux, first = FrameParser(), None, True
        self.store.begin_session()            # a stream can't carry on where it dropped
        self.hls_last = None
        while not self.stop.is_set():
            data = r.read(metaint) if metaint else r.read(8192)
            if not data:
                return
            if first:
                first = False
                if looks_like_ts(data):
                    demux = TSDemux()
            self.bytes_in += len(data)
            self._frames(parser, demux, data)
            if metaint:
                n = r.read(1)
                if not n:
                    return
                if n[0]:
                    raw = r.read(n[0] * 16)
                    m = re.search(rb"StreamTitle='(.*?)';", raw, re.S)
                    if m:
                        self.store.add_title(m.group(1).decode("utf-8", errors="replace"))

    def _hls(self, url, text):
        self.source_kind = "hls"
        pl = parse_playlist(text, url)
        if pl["variants"]:
            url = max(pl["variants"])[1]
            pl = None
        parser, demux, unchanged = FrameParser(), TSDemux(), time.monotonic()
        last, first = self.hls_last, True
        while not self.stop.is_set():
            if pl is None:
                with self.open(url) as r:
                    pl = parse_playlist(r.read(1 << 20).decode("utf-8", errors="replace"), url)
            segs = pl["segments"]
            if first:
                first = False
                if last is not None and segs and segs[0][0] <= last + 1 and last <= segs[-1][0]:
                    # A reconnect: carry on from the next segment, so the recording has no gap.
                    n = segs[-1][0] - last
                    self.log(f"recorder: HLS carried on from segment {last + 1} ({n} to catch up), no gap")
                else:
                    if last is not None and segs:
                        self.log(f"recorder: HLS segment {last + 1} is no longer in the playlist "
                                 f"(it has {segs[0][0]}-{segs[-1][0]}); a gap in the recording")
                    self.store.begin_session()
                    last = None
            new = [s for s in segs if last is None or s[0] > last]
            if last is None:
                new = new[-3:]
            elif new and new[0][0] > last + 1:
                self.log(f"recorder: HLS skipped {new[0][0] - last - 1} segment(s); a gap in the recording")
                self.store.begin_session()
            for seq, seg_url, _ in new:
                with self.open(seg_url, timeout=20) as r:
                    data = r.read()
                self.bytes_in += len(data)
                self._frames(parser, demux if looks_like_ts(data) or demux.pid else None, data)
                last = self.hls_last = seq
            if new:
                unchanged = time.monotonic()
            elif time.monotonic() - unchanged > 4 * pl["target"]:
                raise IOError("the HLS playlist stopped moving")
            if pl["endlist"]:
                return
            self.stop.wait(max(1.0, pl["target"] / 2))
            pl = None


# --------------------------------------------------------------------------
# For the web app
# --------------------------------------------------------------------------
def read_status(service, number, now=None):
    """The station's status for the encoder page: status.json while its process runs, otherwise
    what is on disk."""
    now = time.time() if now is None else now
    d = station_dir(service, number)
    out = {"settings": settings(service), "active": active(service), "dir": d.as_posix(),
           "program": program_name(number), "running": False}
    try:
        st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = None
    if st and now - float(st.get("updated") or 0) <= STALE_STATUS:
        out.update(st)
        out["running"] = True
        return out
    chunks = scan_chunks(d)
    out.update({"bytes": sum(c.size for c in chunks), "chunks": len(chunks),
                "oldest": chunks[0].start if chunks else None,
                "head": chunks[-1].end if chunks else None, "runs": runs(chunks)})
    try:
        out["disk_free"] = shutil.disk_usage(d if d.exists() else d.parent).free
    except OSError:
        out["disk_free"] = None
    return out


def clear_buffer(service, number):
    """Delete a station's recording (only ODCC's own files in its folder). Returns bytes freed."""
    d = station_dir(service, number)
    freed = 0
    if not d.is_dir():
        return 0
    for p in d.iterdir():
        if _CHUNK_RE.match(p.name) or p.suffix in (".part", ".tmp") or p.name in (
                "titles.jsonl", "status.json", "now.json", "state.json", "breaks.json"):
            try:
                freed += p.stat().st_size
                p.unlink()
            except OSError:
                pass
    return freed


def read_now(service, number):
    """What the player is sending now ({"mode", "title", ...}), or None if it isn't running."""
    return read_now_at(station_dir(service, number))


def read_now_at(directory):
    try:
        d = json.loads((Path(directory) / "now.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if time.time() - float(d.get("updated") or 0) > STALE_STATUS:
        return None
    return d
