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

def parse_dabmux_conf(path: Path):
    raw = path.read_text(errors="ignore")
    ensemble = _block(raw, "ensemble")
    general = _block(raw, "general")

    sub_map = {}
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

    parsed_services = []
    for idx, (srv_name, srv_body) in enumerate(_service_blocks(raw), start=1):
        sub = sub_map.get(str(idx), {})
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
