#!/usr/bin/env python3
import concurrent.futures
import json
import os
import re
import ssl
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "/home/odr/opendab-control-center")
from core.project import all_services, read_project, service_number  # noqa: E402

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
PADROOT = Path("/home/odr/pad")
LOG = APP / "logs/odcc-metadata-engine.log"
STATE = APP / "config/metadata-engine-state.json"

POLL_SECONDS = 10
CONNECT_TIMEOUT = 7
SCAN_SECONDS = 15
MAX_BLOCKS = 20
MAX_METAINT = 2 * 1024 * 1024
MAX_SERVICES = 16

INVALID = {
    "", "-", "--", "unknown", "unknown artist", "unknown title",
    "stream", "radio", "n/a", "none", "null"
}

def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def load_project():
    """[(number, service), ...] for every service in every ensemble; PAD folders are radio{number}."""
    try:
        return [(service_number(s), s) for _, _, s in all_services(read_project(PROJECT))]
    except Exception as e:
        log(f"PROJECT ERROR: {e!r}")
        return []

def source_url(service):
    enc = service.get("encoder") or {}
    return str(enc.get("source_url") or service.get("source_url") or "").strip()

def service_name(service, index):
    return str(service.get("name") or service.get("label") or service.get("shortlabel") or f"Radio {index}").strip()

def mode_for(index):
    p = PADROOT / f"radio{index}" / "metadata_mode.txt"
    try:
        v = p.read_text(errors="ignore").strip().upper()
    except Exception:
        v = ""
    return "MANUAL" if v == "MANUAL" else "AUTO"

def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o664)
    os.replace(tmp, path)
    try:
        import pwd
        u = pwd.getpwnam("odr")
        os.chown(path, u.pw_uid, u.pw_gid)
    except Exception:
        pass

def atomic_json(path, obj):
    atomic_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

def clean(value):
    value = (value or "").replace("\x00", "").strip()
    value = re.sub(r"\s+", " ", value)
    value = value.replace(" – ", " - ").replace(" — ", " - ")
    return value

def classify_streamtitle(value):
    value = clean(value)
    if not value or value.lower() in INVALID:
        return {"ok": False, "reason": "empty/invalid StreamTitle"}

    if " - " in value:
        artist, title = [x.strip() for x in value.split(" - ", 1)]
        if artist and title and artist.lower() not in INVALID and title.lower() not in INVALID:
            return {
                "ok": True,
                "kind": "artist_title",
                "artist": artist,
                "title": title,
                "display": f"{artist} - {title}",
            }

    # Free-form programme/radio text is still valid DLS metadata.
    return {
        "ok": True,
        "kind": "radiotext",
        "artist": "",
        "title": value,
        "display": value,
    }

def parse_icy_block(raw):
    if not raw:
        return ""
    text = raw.decode("utf-8", errors="ignore").strip("\x00 \r\n\t")
    m = re.search(r"StreamTitle='(.*?)';", text, re.I | re.S)
    if not m:
        m = re.search(r'StreamTitle="(.*?)";', text, re.I | re.S)
    return clean(m.group(1)) if m else ""

def fetch_icy(url):
    req = urllib.request.Request(
        url,
        headers={
            "Icy-MetaData": "1",
            "User-Agent": "OpenDAB-Control-Center/0.37c",
            "Accept": "*/*",
            "Connection": "close",
        },
    )
    ctx = ssl.create_default_context()
    started = time.monotonic()

    with urllib.request.urlopen(req, timeout=CONNECT_TIMEOUT, context=ctx) as r:
        metaint = r.headers.get("icy-metaint")
        if not metaint:
            return {"ok": False, "reason": "no icy-metaint"}

        try:
            metaint = int(metaint)
        except Exception:
            return {"ok": False, "reason": "invalid icy-metaint"}

        if metaint <= 0 or metaint > MAX_METAINT:
            return {"ok": False, "reason": f"invalid metaint {metaint}"}

        empty_blocks = 0

        for block_no in range(1, MAX_BLOCKS + 1):
            if time.monotonic() - started > SCAN_SECONDS:
                break

            audio = r.read(metaint)
            if len(audio) < metaint:
                return {"ok": False, "reason": "stream ended before metadata"}

            lb = r.read(1)
            if not lb:
                return {"ok": False, "reason": "metadata length missing"}

            meta_len = lb[0] * 16
            if meta_len == 0:
                empty_blocks += 1
                continue

            raw = r.read(meta_len)
            stream_title = parse_icy_block(raw)
            if not stream_title:
                continue

            result = classify_streamtitle(stream_title)
            result["block"] = block_no
            result["empty_blocks_before"] = empty_blocks
            result["raw_title"] = stream_title
            return result

        return {
            "ok": False,
            "reason": f"no usable StreamTitle after {MAX_BLOCKS} blocks/{SCAN_SECONDS}s",
            "empty_blocks": empty_blocks,
        }

def write_result(index, name, url, result):
    d = PADROOT / f"radio{index}"
    d.mkdir(parents=True, exist_ok=True)

    if mode_for(index) == "MANUAL":
        return {"index": index, "name": name, "mode": "MANUAL", "ok": True, "reason": "manual mode"}

    state = {
        "index": index,
        "name": name,
        "source_url": url,
        "mode": "AUTO",
        "updated": int(time.time()),
        **result,
    }
    atomic_json(d / "auto_metadata.json", state)

    if result.get("ok"):
        display = result.get("display", "").strip()
        old = ""
        try:
            old = (d / "dls.txt").read_text(errors="ignore").strip()
        except Exception:
            pass
        if display and old != display:
            atomic_text(d / "dls.txt", display + "\n")
            log(f"radio{index} {name}: {display}")

    return state

def check_one(item):
    index, service = item
    name = service_name(service, index)
    url = source_url(service)

    if mode_for(index) == "MANUAL":
        return {"index": index, "name": name, "mode": "MANUAL", "ok": True, "reason": "manual mode"}

    if not url.startswith(("http://", "https://")):
        return write_result(index, name, url, {"ok": False, "reason": "not an HTTP stream"})

    try:
        result = fetch_icy(url)
    except Exception as e:
        result = {"ok": False, "reason": f"{type(e).__name__}: {e}"}

    return write_result(index, name, url, result)

def save_state(results):
    atomic_json(STATE, {"updated": int(time.time()), "services": results})

def main():
    APP.joinpath("logs").mkdir(parents=True, exist_ok=True)
    PADROOT.mkdir(parents=True, exist_ok=True)
    log("ODCC v0.37c Metadata Engine gestart")

    while True:
        items = load_project()[:MAX_SERVICES]
        results = []

        if items:
            workers = min(8, len(items))
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                futures = [ex.submit(check_one, item) for item in items]
                for f in concurrent.futures.as_completed(futures):
                    try:
                        results.append(f.result())
                    except Exception as e:
                        log(f"WORKER ERROR: {e!r}")

        results.sort(key=lambda x: x.get("index", 999))
        save_state(results)
        time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
