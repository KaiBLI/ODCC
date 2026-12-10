import json
from datetime import datetime, timedelta
from pathlib import Path

from .protection import (
    normalize_broadcast_mode,
    service_profile,
    service_protection_error,
    subchannel_cu,
)

from .reconfig import capacity as reconfig_capacity
from .reconfig import reconfig_enabled
from .schedule import describe_time, is_on_air, is_scheduled, normalize_schedule, windows

PROJECT = Path("/home/odr/opendab-control-center/config/project.json")
TOTAL_CU = 864


def _profile(service):
    return service_profile(service)


def service_cu(service):
    """Capacity units the service's subchannel takes up, or 0 if it can't be worked out.

    An invalid combination (for example a UEP pair that isn't in Table 6) counts
    as 0 here and is reported as an error by get_capacity_summary().
    """
    bitrate = int(service.get("bitrate", 0) or 0)
    protection = int(service.get("protection", 3) or 3)
    if bitrate <= 0 or service_protection_error(service):
        return 0
    return subchannel_cu(service_profile(service), protection, bitrate) or 0


def _peak_horizon(services):
    """Long enough to see every schedule repeat at least once: a week times the longest repeat."""
    longest = 1
    for s in services:
        try:
            slots = normalize_schedule(s.get("schedule"))["slots"]
        except ValueError:
            continue
        longest = max([longest] + [slot["every_weeks"] for slot in slots])
    return timedelta(days=7 * longest + 1)


def peak_on_air(services, now=None):
    """(highest CU on air at once from now on, when it first happens, names on air then).

    24/7 services count all the time. Off-air services still hold their subchannel in the
    mux, so this can never be more than the allocated total; it shows how much of that
    allocation is carrying audio at the busiest time."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    end = now + _peak_horizon(services)
    events = []
    for s in services:
        cu = service_cu(s)
        for on, off in windows(s, now, end):
            events.append((on, 1, cu, s))
            events.append((off, 0, -cu, s))
    events.sort(key=lambda e: (e[0], e[1]))   # at the same moment, offs before ons
    level, best, best_at, live, best_live = 0, 0, None, [], []
    for at, _, delta, s in events:
        level += delta
        if delta > 0:
            live.append(s)
        elif s in live:
            live.remove(s)
        if level > best:
            best, best_at, best_live = level, at, list(live)
    names = [x.get("name") or "unnamed" for x in best_live]
    return best, best_at, names


def get_capacity_summary(mux_index=0, project=None, now=None):
    """Capacity of one ensemble (default: the first)."""
    try:
        data = project if project is not None else json.loads(PROJECT.read_text())
        mux = data["multiplexes"][mux_index]
        services = mux.get("services", [])
    except Exception:
        mux, services = {}, []

    now = now or datetime.now()
    detail = []
    errors = []
    used = 0
    on_air_cu = 0
    for i, service in enumerate(services, 1):
        cu = service_cu(service)
        used += cu
        on_air = is_on_air(service, now)
        if on_air:
            on_air_cu += cu
        name = service.get("name") or service.get("label") or f"Radio {i}"
        error = service_protection_error(service)
        if error:
            errors.append(f"{name}: {error}")
        detail.append({
            "index": i,
            "name": name,
            "bitrate": int(service.get("bitrate", 0) or 0),
            "protection": int(service.get("protection", 3) or 3),
            "profile": _profile(service),
            "mode": normalize_broadcast_mode(service),
            "cu": cu,
            "error": error,
            "scheduled": is_scheduled(service),
            "on_air": on_air,
        })

    # With runtime reconfiguration the mux starts at each sub-channel's start size and
    # odcc-scheduler resizes from there, so what must fit is the start and the peak.
    resize = reconfig_capacity(mux, now) if reconfig_enabled(mux) else None
    if resize:
        used = resize["start_cu"]

    free = max(0, TOTAL_CU - used)
    percent = round((used / TOTAL_CU) * 100, 1) if TOTAL_CU else 0
    peak, peak_at, peak_names = peak_on_air(services, now)
    return {
        # Allocated: every subchannel in the mux config, on air or not. This is what
        # ODR-DabMux reserves and refuses to start above, so over_capacity is based on it.
        "on_air_cu": on_air_cu,
        "off_air_cu": used - on_air_cu,
        "on_air_services": sum(1 for d in detail if d["on_air"]),
        "scheduled_services": sum(1 for d in detail if d["scheduled"]),
        "peak_on_air_cu": peak,
        "peak_on_air_at": describe_time(peak_at, now) if peak_at and peak_at > now else ("now" if peak_at else None),
        "peak_on_air_services": peak_names,
        "peak_over_capacity": peak > TOTAL_CU,
        "used": used,
        "total": TOTAL_CU,
        "free": free,
        "percent": percent,
        "services": len(services),
        "detail": detail,
        "errors": errors,
        "over_capacity": used > TOTAL_CU or bool(resize and resize["peak_cu"] > TOTAL_CU),
        # None unless runtime reconfiguration is on: {"start_cu", "now_cu", "peak_cu", "peak_at"}.
        "reconfig": resize,
    }
