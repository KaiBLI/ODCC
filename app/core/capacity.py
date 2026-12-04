import json
from pathlib import Path

from .protection import (
    normalize_broadcast_mode,
    service_profile,
    service_protection_error,
    subchannel_cu,
)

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


def get_capacity_summary(mux_index=0, project=None):
    """Capacity of one ensemble (default: the first)."""
    try:
        data = project if project is not None else json.loads(PROJECT.read_text())
        services = data["multiplexes"][mux_index].get("services", [])
    except Exception:
        services = []

    detail = []
    errors = []
    used = 0
    for i, service in enumerate(services, 1):
        cu = service_cu(service)
        used += cu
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
        })

    free = max(0, TOTAL_CU - used)
    percent = round((used / TOTAL_CU) * 100, 1) if TOTAL_CU else 0
    return {
        "used": used,
        "total": TOTAL_CU,
        "free": free,
        "percent": percent,
        "services": len(services),
        "detail": detail,
        "errors": errors,
        "over_capacity": used > TOTAL_CU,
    }
