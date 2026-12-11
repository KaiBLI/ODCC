import json
from datetime import datetime
from pathlib import Path

from .protection import (
    normalize_broadcast_mode,
    service_profile,
    service_protection_error,
    subchannel_cu,
)

from .reconfig import audio_size, size_cu
from .reconfig import capacity as reconfig_capacity
from .reconfig import peak_on_air as _peak_on_air
from .reconfig import reconfig_enabled
from .schedule import describe_time, is_on_air, is_scheduled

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


def peak_on_air(services, now=None, resizing=False):
    """(highest CU on air at once from now on, when it first happens, names on air then).

    24/7 services count all the time, off-air services not at all: their sub-channel stays in
    the mux but carries no audio. resizing: runtime reconfiguration is on, so a service in a
    bitrate slot counts at the slot's size (see reconfig.peak_on_air)."""
    return _peak_on_air(services, now, resizing)


def _on_air_cu(service, now, resizing):
    """What the service carries audio in now: its slot's size with resizing, else its own."""
    if not is_on_air(service, now):
        return 0
    return size_cu(audio_size(service, now)) if resizing else service_cu(service)


def get_capacity_summary(mux_index=0, project=None, now=None):
    """Capacity of one ensemble (default: the first)."""
    try:
        data = project if project is not None else json.loads(PROJECT.read_text())
        mux = data["multiplexes"][mux_index]
        services = mux.get("services", [])
    except Exception:
        mux, services = {}, []

    now = now or datetime.now()
    resizing = reconfig_enabled(mux)
    detail = []
    errors = []
    used = 0
    on_air_cu = 0
    for i, service in enumerate(services, 1):
        cu = service_cu(service)
        used += cu
        on_air = is_on_air(service, now)
        on_air_cu += _on_air_cu(service, now, resizing)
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
    resize = reconfig_capacity(mux, now) if resizing else None
    # Allocated now: with resizing, the sub-channels' sizes at the moment (off-air ones shrunk).
    allocated_now = used
    if resize:
        used = resize["start_cu"]
        allocated_now = resize["now_cu"]

    free = max(0, TOTAL_CU - used)
    percent = round((used / TOTAL_CU) * 100, 1) if TOTAL_CU else 0
    peak, peak_at, peak_names = peak_on_air(services, now, resizing)
    return {
        # Allocated: every subchannel in the mux config, on air or not. This is what
        # ODR-DabMux reserves and refuses to start above, so over_capacity is based on it.
        "on_air_cu": on_air_cu,
        # Allocated now but carrying no audio: off-air services' sub-channels.
        "off_air_cu": max(0, allocated_now - on_air_cu),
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
