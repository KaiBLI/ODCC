"""BBC metadata workaround: song titles for BBC stations.

The BBC's streams (HLS) carry no song titles. The BBC's own now-playing service, which
bbc.co.uk and BBC Sounds use, does:
  https://rms.api.bbc.co.uk/v2/services/<id>/segments/latest
where <id> is the station's BBC name, such as bbc_radio_two or bbc_6music. That name is in the
BBC's stream URLs (.../bbc_radio_two/bbc_radio_two.isml/...), so it is taken from there.

The service is unofficial: the BBC may change or block it. It reports what is on air now, ahead
of the stream (HLS runs about half a minute behind the broadcast), so each title is held back
DELAY_SECONDS before it is shown.

Per station: service["sls"]["bbc_metadata"] (the checkbox on the PAD / SLS page).
"""
import json
import re
import urllib.request
from collections import deque

API = "https://rms.api.bbc.co.uk/v2/services/{sid}/segments/latest?experience=domestic&offset=0&limit=2"
POLL_SECONDS = 15
DELAY_SECONDS = 30
USER_AGENT = "Mozilla/5.0 (compatible; OpenDAB-Control-Center/0.5)"
_ID_RE = re.compile(r"(?<![a-z0-9_])(bbc_[a-z0-9_]+)")


def _source(service):
    enc = (service or {}).get("encoder") or {}
    return str(enc.get("source_url") or (service or {}).get("source_url") or "")


def enabled(service):
    return bool(((service or {}).get("sls") or {}).get("bbc_metadata"))


def detect_id(url):
    """The BBC station name in a stream URL (bbc_radio_two, bbc_6music, ...), or None."""
    m = _ID_RE.search(str(url or "").lower())
    return m.group(1) if m else None


def service_id(service):
    return detect_id(_source(service))


def station_settings(service):
    return {"enabled": enabled(service), "service_id": service_id(service)}


def set_station(service, on):
    """Store the station's checkbox on its service (in place)."""
    sls = dict(service.get("sls") or {})
    sls["bbc_metadata"] = bool(on)
    service["sls"] = sls


def parse(data):
    """The song on air now from the service's reply, as the metadata engine's title results."""
    for seg in (data or {}).get("data") or []:
        offset = seg.get("offset") or {}
        titles = seg.get("titles") or {}
        if not offset.get("now_playing"):
            continue
        artist = " ".join(str(titles.get("primary") or "").split())
        title = " ".join(str(titles.get("secondary") or "").split())
        if seg.get("segment_type") == "music" and artist and title:
            return {"ok": True, "kind": "artist_title", "artist": artist, "title": title,
                    "display": f"{artist} - {title}"}
    return {"ok": False, "reason": "no song on air now (BBC)"}


def fetch_now(sid, timeout=10):
    """The song on air now on BBC station sid. Never raises."""
    if not sid:
        return {"ok": False, "reason": "no BBC station name in the stream URL"}
    try:
        req = urllib.request.Request(API.format(sid=sid), headers={"User-Agent": USER_AGENT,
                                                                   "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(512 * 1024).decode("utf-8", errors="replace"))
    except Exception as e:
        return {"ok": False, "reason": f"BBC now playing: {type(e).__name__}: {e}"}
    return parse(data)


def same(a, b):
    return (a or {}).get("ok") == (b or {}).get("ok") and \
        (a or {}).get("artist") == (b or {}).get("artist") and (a or {}).get("title") == (b or {}).get("title")


class DelayLine:
    """Holds each new value back `delay` seconds: push(now, value); current(now)."""

    def __init__(self, delay=DELAY_SECONDS):
        self.delay = delay
        self.items = deque()

    def push(self, now, value):
        if not self.items or not same(self.items[-1][1], value):
            self.items.append((now, value))

    def current(self, now):
        due = now - self.delay
        while len(self.items) > 1 and self.items[1][0] <= due:
            self.items.popleft()
        if self.items and self.items[0][0] <= due:
            return self.items[0][1]
        return None
