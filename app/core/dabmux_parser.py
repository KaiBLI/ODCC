import re
from pathlib import Path

from .protection import default_profile, mode_from_mux_type, normalize_profile

def _block(text: str, name: str) -> str:
    m = re.search(rf'{name}\s*\{{(.*?)\n\}}', text, re.S)
    return m.group(1) if m else ""

def _val(block: str, key: str, default=None):
    m = re.search(rf'^\s*{re.escape(key)}\s+("?)(.*?)\1\s*$', block, re.M)
    return m.group(2).strip() if m else default

def _service_blocks(text: str):
    services = _block(text, "services")
    return re.findall(r'(srv_[\w\d_]+)\s*\{(.*?)\n\s*\}', services, re.S)

def _subchannel_blocks(text: str):
    subs = _block(text, "subchannels")
    return re.findall(r'(sub_[\w\d_]+)\s*\{(.*?)\n\s*\}', subs, re.S)

def _component_blocks(text: str):
    comps = _block(text, "components")
    return re.findall(r'([\w\d_-]+)\s*\{(.*?)\n\s*\}', comps, re.S)

def parse_dabmux_conf(path: Path):
    """The ensemble and its services, as ODCC stores them.

    A service with more than one component becomes the primary service followed by one
    entry per secondary component; those carry "primary_ref", the position of their
    primary in the returned list, for the caller to turn into "primary" once services
    have numbers."""
    raw = path.read_text(errors="ignore")
    ensemble = _block(raw, "ensemble")
    general = _block(raw, "general")

    sub_map = {}
    by_name = {}
    for sub_name, sub_body in _subchannel_blocks(raw):
        sid = _val(sub_body, "id", "0")
        port = 9000
        inp = _val(sub_body, "inputfile", "")
        pm = re.search(r':(\d+)"?$', inp)
        if pm:
            port = int(pm.group(1))
        mode = mode_from_mux_type(_val(sub_body, "type", "dabplus"))
        sub_map[str(sid)] = {
            "sub_name": sub_name,
            "bitrate": int(_val(sub_body, "bitrate", 96)),
            "protection": int(_val(sub_body, "protection", 3)),
            "zmq_port": port,
            "broadcast_mode": mode,
            "protection_profile": normalize_profile(_val(sub_body, "protection-profile", ""), mode),
        }
        by_name[sub_name] = sub_map[str(sid)]

    # service block name -> [(subchannel name, component label, short label)] in config order
    comps = {}
    for _, body in _component_blocks(raw):
        srv, sub = _val(body, "service"), _val(body, "subchannel")
        if srv and sub:
            comps.setdefault(srv, []).append((sub, _val(body, "label"), _val(body, "shortlabel")))

    def from_sub(sub):
        return {
            "bitrate": int(sub.get("bitrate", 96)),
            "protection": int(sub.get("protection", 3)),
            "broadcast_mode": sub.get("broadcast_mode", "dabplus"),
            "protection_profile": sub.get("protection_profile", default_profile(sub.get("broadcast_mode", "dabplus"))),
        }

    parsed_services = []
    for idx, (srv_name, srv_body) in enumerate(_service_blocks(raw), start=1):
        linked = comps.get(srv_name) or []
        # Without a components section, subchannel N belongs to service N (older ODCC configs).
        sub = by_name.get(linked[0][0], {}) if linked else sub_map.get(str(idx), {})
        label = _val(srv_body, "label", f"Radio {idx}")
        parsed_services.append({
            "name": label,
            "shortlabel": _val(srv_body, "shortlabel", label[:8])[:8],
            "service_id": _val(srv_body, "id", hex(0x8030 + idx)),
            "pty": int(_val(srv_body, "pty", 10)),
            "language": int(_val(srv_body, "language", 29)),
            "bitrate": int(sub.get("bitrate", 96)),
            "protection": int(sub.get("protection", 3)),
            "zmq_port": int(sub.get("zmq_port", 9000 + idx)),
            "broadcast_mode": sub.get("broadcast_mode", "dabplus"),
            "protection_profile": sub.get("protection_profile", default_profile(sub.get("broadcast_mode", "dabplus"))),
        })
        primary_ref = len(parsed_services) - 1
        for n, (sub_name, clabel, cshort) in enumerate(linked[1:], 1):
            csub = by_name.get(sub_name, {})
            cname = (clabel or f"{label} {n + 1}")[:16]
            parsed_services.append({
                "name": cname,
                "shortlabel": (cshort or cname[:8])[:8],
                "primary_ref": primary_ref,
                "zmq_port": int(csub.get("zmq_port", 9000 + idx)),
                **from_sub(csub),
            })

    return {
        "label": _val(ensemble, "label", "Imported Mux"),
        "shortlabel": _val(ensemble, "shortlabel", "IMPMUX")[:8],
        "ensemble_id": _val(ensemble, "id", "0x8037"),
        "ecc": _val(ensemble, "ecc", "0xE3"),
        "international_table": int(_val(ensemble, "international-table", 1)),
        "local_time_offset": _val(ensemble, "local-time-offset", "auto"),
        "sfn": str(_val(general, "tist", "false")).lower() == "true",
        "tist_offset": int(_val(general, "tist_offset", 0)),
        "services": parsed_services,
        "raw": raw,
    }
