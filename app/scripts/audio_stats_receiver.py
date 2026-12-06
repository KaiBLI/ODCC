#!/usr/bin/env python3
import json
import os
import selectors
import socket
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, "/home/odr/opendab-control-center")
from core.project import all_services, read_project, service_number  # noqa: E402

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config" / "project.json"
RUN_DIR = Path("/home/odr/opendab-control-center/run")
OUT = RUN_DIR / "audiolevels.json"

sel = selectors.DefaultSelector()
sockets = {}
latest = {}
history = {}

# Each odr-audioenc message holds the peak since its previous message: every 24 ms for MP2,
# once per superframe for DAB+. The pages poll every 40 ms, so report the highest peak
# over a slightly longer window, or some MP2 peaks would fall between polls. Keep it short:
# a longer window holds each peak on screen for several polls and the meters look sluggish.
PEAK_WINDOW_S = 0.06
last_sync = 0.0

def service_numbers():
    """Permanent numbers of all services in all ensembles; their encoders send to radioN sockets."""
    try:
        return {service_number(s) for _, _, s in all_services(read_project(PROJECT))}
    except Exception as exc:
        log_error("project", exc)
        return None

def socket_path(idx):
    return f"/tmp/odcc-audioenc-radio{idx}.stats"

def add_socket(idx):
    path = socket_path(idx)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass

    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    s.bind(path)
    s.setblocking(False)
    sel.register(s, selectors.EVENT_READ, data=idx)
    sockets[idx] = (s, path)

def remove_socket(idx):
    item = sockets.pop(idx, None)
    if not item:
        return
    s, path = item
    try:
        sel.unregister(s)
    except Exception:
        pass
    try:
        s.close()
    except Exception:
        pass
    try:
        os.unlink(path)
    except Exception:
        pass
    latest.pop(str(idx), None)
    history.pop(idx, None)

def sync_sockets():
    wanted = service_numbers()
    if wanted is None:
        return  # Unreadable project (mid-write?): keep the sockets we have.
    current = set(sockets)

    for idx in sorted(current - wanted):
        remove_socket(idx)

    for idx in sorted(wanted - current):
        add_socket(idx)

_last_errors = {}


def log_error(where, exc):
    """Report a failure to stderr (supervisor's .err log), at most once a minute per kind."""
    key = (where, type(exc).__name__, str(exc))
    now = time.time()
    if now - _last_errors.get(key, 0) >= 60:
        _last_errors[key] = now
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} audio stats {where}: {exc!r}", file=sys.stderr, flush=True)


def save():
    # Recreate the folder each time: a reinstall can delete it while this process keeps running.
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_name(OUT.name + ".tmp")
    tmp.write_text(json.dumps(latest))
    os.replace(tmp, OUT)


def parse_stats(payload):
    """Levels and drift counters from one odr-audioenc stats datagram (JSON)."""
    data = json.loads(payload.decode("utf-8", errors="ignore"))
    lv = data.get("audiolevels", {})
    dc = data.get("driftcompensation", {})
    return {
        "left": int(lv.get("left", 0) or 0),
        "right": int(lv.get("right", 0) or 0),
        "underruns": int(dc.get("underruns", 0) or 0),
        "overruns": int(dc.get("overruns", 0) or 0),
        "updated": time.time(),
    }


def record(idx, entry):
    """Store one parsed message, with left/right as the peak over the last PEAK_WINDOW_S."""
    h = history.setdefault(idx, deque())
    h.append((entry["updated"], entry["left"], entry["right"]))
    while h and entry["updated"] - h[0][0] > PEAK_WINDOW_S:
        h.popleft()
    latest[str(idx)] = dict(entry, left=max(x[1] for x in h), right=max(x[2] for x in h))


def main():
    global last_sync
    sync_sockets()
    try:
        save()
    except Exception as exc:
        log_error("save", exc)

    try:
        while True:
            now = time.time()
            if now - last_sync >= 2:
                sync_sockets()
                last_sync = now

            for key, _ in sel.select(timeout=0.5):
                try:
                    record(key.data, parse_stats(key.fileobj.recv(4096)))
                except Exception as exc:
                    log_error(f"radio{key.data} message", exc)
                    continue
                try:
                    save()
                except Exception as exc:
                    log_error("save", exc)
    finally:
        for idx in list(sockets):
            remove_socket(idx)


if __name__ == "__main__":
    main()
