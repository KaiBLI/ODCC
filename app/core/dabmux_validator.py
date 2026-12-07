import re
from pathlib import Path

from .codec_rules import MP2_BITRATES
from .protection import default_profile, mode_from_mux_type, protection_error

def _section_exists(text: str, name: str) -> bool:
    return re.search(rf'^\s*{re.escape(name)}\s*\{{', text, re.M) is not None

def _section(text: str, name: str) -> str:
    m = re.search(rf'{name}\s*\{{(.*?)\n\}}', text, re.S)
    return m.group(1) if m else ""

def _count_blocks(text: str, section: str, prefix: str) -> int:
    body = _section(text, section)
    return len(re.findall(rf'^\s*{re.escape(prefix)}[\w\d_]*\s*\{{', body, re.M))

def _find_ports(text: str):
    ports = []
    for m in re.finditer(r':(\d+)', text):
        try:
            p = int(m.group(1))
            if 1 <= p <= 65535:
                ports.append(p)
        except Exception:
            pass
    return ports

def _brace_balance(text: str):
    balance = 0
    min_balance = 0
    for raw in text.splitlines():
        line = raw.split(";", 1)[0]
        balance += line.count("{")
        balance -= line.count("}")
        min_balance = min(min_balance, balance)
    return balance, min_balance

def _parse_ecc(value):
    try:
        return int(str(value).strip(), 0)
    except (TypeError, ValueError):
        return None


def analyze_dabmux_conf(path: Path, expected_ecc=None, country=None):
    """Check a dabmux.conf. expected_ecc and country are the ensemble's
    settings in ODCC; when given, the config's ECC is checked against them."""
    if not path.exists():
        return {"ok": False, "checks": [{"level": "error", "text": "dabmux.conf not found"}], "summary": {"services":0,"subchannels":0,"components":0,"ports":[],"size":0}}

    text = path.read_text(errors="ignore")
    checks = []

    def ok(msg): checks.append({"level": "ok", "text": msg})
    def warn(msg): checks.append({"level": "warn", "text": msg})
    def err(msg): checks.append({"level": "error", "text": msg})

    for sec in ["general", "ensemble", "services", "subchannels", "components", "outputs"]:
        ok(f"{sec} section present") if _section_exists(text, sec) else err(f"{sec} section missing")

    balance, min_balance = _brace_balance(text)
    if balance == 0 and min_balance >= 0:
        ok("braces appear correctly closed")
    else:
        err(f"brace problem: balance={balance}, min={min_balance}")

    services = _count_blocks(text, "services", "srv_")
    subchannels = _count_blocks(text, "subchannels", "sub_")
    components = _count_blocks(text, "components", "comp_")

    ok(f"{services} services found") if services > 0 else err("no services found")
    ok(f"{subchannels} subchannels found") if subchannels > 0 else err("no subchannels found")
    ok(f"{components} components found") if components > 0 else err("no components found")

    # Each component links one service to one subchannel. A service with secondary
    # components has more than one, so there can be more components than services.
    if subchannels and components and subchannels != components:
        warn(f"number of components ({components}) does not match subchannels ({subchannels})")
    if services and components and services > components:
        warn(f"{services - components} service(s) without a component")
    if components > services:
        ok(f"{components - services} secondary component(s) found")

    if re.search(r'^\s*tist\s+true', text, re.I | re.M):
        ok("SFN/TIST is on")
    else:
        warn("SFN/TIST is off")

    m = re.search(r'^\s*ecc\s+"?([^"\s;]+)', text, re.I | re.M)
    found = m.group(1) if m else None
    where = f" ({country})" if country else ""
    if found is None:
        warn("no ECC set")
    elif _parse_ecc(found) is None:
        err(f"ECC {found!r} is not a valid number")
    elif expected_ecc is None or _parse_ecc(expected_ecc) is None:
        ok(f"ECC {found}")
    elif _parse_ecc(found) == _parse_ecc(expected_ecc):
        ok(f"ECC {found} matches the ensemble's country{where}")
    else:
        warn(f"ECC is {found}, but the ensemble's country{where} uses {expected_ecc}")

    if re.search(r'^\s*remotecontrol\s*\{', text, re.M):
        ok("remotecontrol section active")
    elif re.search(r'^\s*;\s*remotecontrol\s*\{', text, re.M):
        warn("remotecontrol section commented out")
    else:
        warn("remotecontrol section missing")

    if re.search(r'^\s*;\s*remotecontrol\s*\{', text, re.M) and re.search(r'^\s*\}\s*$', text, re.M):
        warn("possibly half-commented-out remotecontrol block found")

    if "figtype 0x2" in text:
        warn("figtype 0x2 used; may give a deprecation warning, but still works")

    ports = _find_ports(text)
    duplicates = sorted({p for p in ports if ports.count(p) > 1})
    if duplicates:
        warn("duplicate ports found in config: " + ", ".join(map(str, duplicates)))
    else:
        ok("no duplicate ports found in config")

    mp2_subchannels = 0
    aac_subchannels = 0
    for sub_name, body in re.findall(r'(sub_[\w\d_]+)\s*\{(.*?)\n\s*\}', _section(text, "subchannels"), re.S):
        def val(key):
            m = re.search(rf'^\s*{re.escape(key)}\s+"?([^"\n]*?)"?\s*$', body, re.M)
            return m.group(1).strip() if m else None

        sub_type = (val("type") or "").lower()
        if sub_type not in ("audio", "dabplus", "data", "packet", "enhancedpacket"):
            err(f"{sub_name}: unknown type {sub_type!r} (ODR-DabMux only accepts audio, dabplus, data, packet, enhancedpacket)")
            continue
        if sub_type not in ("audio", "dabplus"):
            continue

        mode = mode_from_mux_type(sub_type)
        if mode == "dab":
            mp2_subchannels += 1
        else:
            aac_subchannels += 1

        profile = (val("protection-profile") or default_profile(mode)).upper()
        problem = protection_error(mode, profile, val("protection") or 0, val("bitrate") or 0)
        if problem:
            err(f"{sub_name}: {problem}")

        try:
            kbps = int(val("bitrate") or 0)
        except ValueError:
            kbps = 0
        if mode == "dab" and kbps and not any(kbps in rates for rates in MP2_BITRATES.values()):
            warn(f"{sub_name}: no MP2 encoder can deliver {kbps} kbps (odr-audioenc stops at this bitrate)")

    if mp2_subchannels:
        ok(f"{mp2_subchannels} legacy DAB (MP2) subchannel(s) found")
    if aac_subchannels:
        ok(f"{aac_subchannels} DAB+ subchannel(s) found")

    summary = {"services": services, "subchannels": subchannels, "components": components, "ports": sorted(set(ports)), "size": path.stat().st_size}
    is_ok = not any(c["level"] == "error" for c in checks)
    return {"ok": is_ok, "checks": checks, "summary": summary}
