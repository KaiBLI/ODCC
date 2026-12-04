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

def analyze_dabmux_conf(path: Path):
    if not path.exists():
        return {"ok": False, "checks": [{"level": "error", "text": "dabmux.conf niet gevonden"}], "summary": {"services":0,"subchannels":0,"components":0,"ports":[],"size":0}}

    text = path.read_text(errors="ignore")
    checks = []

    def ok(msg): checks.append({"level": "ok", "text": msg})
    def warn(msg): checks.append({"level": "warn", "text": msg})
    def err(msg): checks.append({"level": "error", "text": msg})

    for sec in ["general", "ensemble", "services", "subchannels", "components", "outputs"]:
        ok(f"{sec} section aanwezig") if _section_exists(text, sec) else err(f"{sec} section ontbreekt")

    balance, min_balance = _brace_balance(text)
    if balance == 0 and min_balance >= 0:
        ok("accolades lijken correct gesloten")
    else:
        err(f"accolade-probleem: balance={balance}, min={min_balance}")

    services = _count_blocks(text, "services", "srv_")
    subchannels = _count_blocks(text, "subchannels", "sub_")
    components = _count_blocks(text, "components", "comp_")

    ok(f"{services} services gevonden") if services > 0 else err("geen services gevonden")
    ok(f"{subchannels} subchannels gevonden") if subchannels > 0 else err("geen subchannels gevonden")
    ok(f"{components} components gevonden") if components > 0 else err("geen components gevonden")

    if services and subchannels and services != subchannels:
        warn(f"aantal services ({services}) is niet gelijk aan subchannels ({subchannels})")
    if services and components and services != components:
        warn(f"aantal services ({services}) is niet gelijk aan components ({components})")

    if re.search(r'^\s*tist\s+true', text, re.I | re.M):
        ok("SFN/TIST staat aan")
    else:
        warn("SFN/TIST staat uit")

    if re.search(r'^\s*ecc\s+0xE3', text, re.I | re.M):
        ok("ECC 0xE3 Nederland")
    else:
        warn("ECC is niet 0xE3")

    if re.search(r'^\s*remotecontrol\s*\{', text, re.M):
        ok("remotecontrol section actief")
    elif re.search(r'^\s*;\s*remotecontrol\s*\{', text, re.M):
        warn("remotecontrol section uitgecommentarieerd")
    else:
        warn("remotecontrol section ontbreekt")

    if re.search(r'^\s*;\s*remotecontrol\s*\{', text, re.M) and re.search(r'^\s*\}\s*$', text, re.M):
        warn("mogelijk half uitgecommentarieerd remotecontrol-blok gevonden")

    if "figtype 0x2" in text:
        warn("figtype 0x2 gebruikt; deprecated waarschuwing mogelijk, maar werkt nog")

    ports = _find_ports(text)
    duplicates = sorted({p for p in ports if ports.count(p) > 1})
    if duplicates:
        warn("dubbele poorten gevonden in configtekst: " + ", ".join(map(str, duplicates)))
    else:
        ok("geen dubbele poorten in configtekst gevonden")

    mp2_subchannels = 0
    aac_subchannels = 0
    for sub_name, body in re.findall(r'(sub_[\w\d_]+)\s*\{(.*?)\n\s*\}', _section(text, "subchannels"), re.S):
        def val(key):
            m = re.search(rf'^\s*{re.escape(key)}\s+"?([^"\n]*?)"?\s*$', body, re.M)
            return m.group(1).strip() if m else None

        sub_type = (val("type") or "").lower()
        if sub_type not in ("audio", "dabplus", "data", "packet", "enhancedpacket"):
            err(f"{sub_name}: onbekend type {sub_type!r} (ODR-DabMux kent alleen audio, dabplus, data, packet, enhancedpacket)")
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
            warn(f"{sub_name}: geen MP2-encoder kan {kbps} kbps leveren (odr-audioenc stopt bij deze bitrate)")

    if mp2_subchannels:
        ok(f"{mp2_subchannels} legacy DAB (MP2) subchannel(s) gevonden")
    if aac_subchannels:
        ok(f"{aac_subchannels} DAB+ subchannel(s) gevonden")

    summary = {"services": services, "subchannels": subchannels, "components": components, "ports": sorted(set(ports)), "size": path.stat().st_size}
    is_ok = not any(c["level"] == "error" for c in checks)
    return {"ok": is_ok, "checks": checks, "summary": summary}
