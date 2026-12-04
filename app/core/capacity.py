import json
from pathlib import Path

PROJECT = Path("/home/odr/opendab-control-center/config/project.json")
TOTAL_CU = 864
EEP_A_RATES = {1: 1/4, 2: 3/8, 3: 1/2, 4: 3/4}
EEP_B_RATES = {1: 4/9, 2: 4/7, 3: 4/6, 4: 4/5}

def _profile(service):
    p = service.get("protection_profile") or service.get("protection-profile") or service.get("profile") or "EEP_A"
    return str(p).upper().replace("-", "_")

def service_cu(service):
    bitrate = int(service.get("bitrate", 0) or 0)
    protection = int(service.get("protection", 3) or 3)
    profile = _profile(service)
    if bitrate <= 0:
        return 0
    if profile in ("EEP_A", "EEPA"):
        rate = EEP_A_RATES.get(protection, EEP_A_RATES[3])
    elif profile in ("EEP_B", "EEPB"):
        rate = EEP_B_RATES.get(protection, EEP_B_RATES[3])
    else:
        rate = EEP_A_RATES.get(protection, EEP_A_RATES[3])
    return int(round((bitrate * 24.0) / rate / 64.0))

def get_capacity_summary():
    try:
        data = json.loads(PROJECT.read_text())
        services = data["multiplexes"][0].get("services", [])
    except Exception:
        services = []

    detail = []
    used = 0
    for i, service in enumerate(services, 1):
        cu = service_cu(service)
        used += cu
        detail.append({
            "index": i,
            "name": service.get("name") or service.get("label") or f"Radio {i}",
            "bitrate": int(service.get("bitrate", 0) or 0),
            "protection": int(service.get("protection", 3) or 3),
            "profile": _profile(service),
            "cu": cu,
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
        "over_capacity": used > TOTAL_CU,
    }
