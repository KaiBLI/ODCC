"""The Now Playing page: what every station of an ensemble is playing, with its recent history.

History: PADROOT/radio<N>/history.json, newest first, [{"artist", "title", "at" (epoch s)}].
odcc-metadata-engine records a song each time the ICY title changes (AUTO); a manual update
from the PAD page is recorded too. A repeat of the newest entry is not recorded again.
"""
import json
import os
import time
from datetime import datetime, timedelta

from . import pad_dashboard as pad
from .components import find_primary, is_secondary
from .project import service_number
from .schedule import is_on_air, is_scheduled, windows

HISTORY_LEN = 12
STALE_SECONDS = 300       # an AUTO station whose stream wasn't read for this long is "stale"


def _history_path(number, root=None):
    return (root or pad.PADROOT) / f"radio{number}" / "history.json"


def read_history(number, root=None):
    try:
        data = json.loads(_history_path(number, root).read_text(encoding="utf-8"))
        return [h for h in data if isinstance(h, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def record(number, artist, title, now=None, root=None):
    """Put artist/title at the top of station number's history, unless it is already there.
    Returns True if it was recorded. Never raises: history is a nicety."""
    artist, title = (artist or "").strip(), (title or "").strip()
    if not (artist or title):
        return False
    history = read_history(number, root)
    if history and history[0].get("artist", "") == artist and history[0].get("title", "") == title:
        return False
    history.insert(0, {"artist": artist, "title": title, "at": int(now or time.time())})
    path = _history_path(number, root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(history[:HISTORY_LEN], ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return False
    try:        # the engine may run as root: keep the file the odr user's, like dls.txt
        import pwd
        u = pwd.getpwnam("odr")
        os.chown(path, u.pw_uid, u.pw_gid)
    except Exception:
        pass
    return True


def _logo_url(number):
    path = pad.PADROOT / f"radio{number}" / "slides" / "station-logo.png"
    try:
        return f"/api/now-playing/logo/{number}?v={int(path.stat().st_mtime)}"
    except OSError:
        return None


def _next_on_air(service, now):
    try:
        upcoming = windows(service, now, now + timedelta(days=8))
    except Exception:
        return None
    for on, _ in upcoming or []:
        if on > now:
            return on
    return None


def station(mux, service, programs, now=None, clock=None):
    """One station's card data."""
    now = now or datetime.now()
    clock = clock or time.time()
    n = service_number(service)
    playing = pad.station_now(n)
    history = read_history(n)
    current = (playing["artist"], playing["title"])
    since = None
    if history and (history[0].get("artist", ""), history[0].get("title", "")) == current:
        since = history[0].get("at")
        history = history[1:]

    audio = programs.get(f"odcc-audioenc-radio{n}", {}).get("state")
    pad_state = programs.get(f"odcc-padenc-radio{n}", {}).get("state")
    on_air = is_on_air(service, now)
    if not on_air:
        status = "off_air"
    elif programs and audio != "RUNNING" and not (service.get("encoder") or {}).get("external"):
        # An external encoder runs outside ODCC: supervisor knows nothing about it.
        status = "encoder_stopped"
    elif playing["mode"] == "AUTO" and (playing["ok"] is False or not playing["updated"]
                                         or clock - playing["updated"] > STALE_SECONDS):
        status = "no_metadata"
    else:
        status = "on_air"
    back = _next_on_air(service, now) if not on_air else None
    primary = find_primary(mux.get("services") or [], service) if is_secondary(service) else None

    return {
        "number": n,
        "name": service.get("name") or service.get("label") or f"Radio {n}",
        "shortlabel": service.get("shortlabel") or "",
        "codec": "DAB+" if service.get("broadcast_mode") != "dab" else "DAB",
        "bitrate": service.get("bitrate"),
        "secondary_of": (primary.get("name") or primary.get("label")) if primary else None,
        "scheduled": is_scheduled(service),
        "status": status,
        "back_on_air": back.isoformat(timespec="minutes") if back else None,
        "mode": playing["mode"],
        "artist": playing["artist"],
        "title": playing["title"],
        "dls": playing["dls"],
        "since": since,
        "updated": playing["updated"],
        "audio": audio,
        "pad": pad_state,
        "logo": _logo_url(n),
        "history": history[:5],
    }


def now_playing(mux, now=None):
    """Every station of one ensemble, in ensemble order."""
    programs = pad._helper_get("/status").get("programs", {}) or {}
    stations = [station(mux, s, programs, now) for s in mux.get("services") or []
                if service_number(s) is not None]
    counts = {k: sum(1 for s in stations if s["status"] == k)
              for k in ("on_air", "no_metadata", "encoder_stopped", "off_air")}
    return {
        "ensemble": mux.get("label"),
        "mux": mux.get("id"),
        "channel": mux.get("channel"),
        "now": int(time.time()),
        "counts": counts,
        "stations": stations,
        "supervisor": bool(programs),
    }
