#!/usr/bin/env python3
import json
import os
import selectors
import socket
import time
from pathlib import Path

PROJECT = Path("/home/odr/opendab-control-center/config/project.json")
RUN_DIR = Path("/home/odr/opendab-control-center/run")
OUT = RUN_DIR / "audiolevels.json"
RUN_DIR.mkdir(parents=True, exist_ok=True)

sel = selectors.DefaultSelector()
sockets = {}
latest = {}
last_sync = 0.0

def service_count():
    try:
        d = json.loads(PROJECT.read_text())
        return len(d["multiplexes"][0].get("services", []))
    except Exception:
        return 0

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

def sync_sockets():
    n = service_count()
    wanted = set(range(1, n + 1))
    current = set(sockets)

    for idx in sorted(current - wanted):
        remove_socket(idx)

    for idx in sorted(wanted - current):
        add_socket(idx)

def save():
    tmp = OUT.with_name(OUT.name + ".tmp")
    tmp.write_text(json.dumps(latest))
    os.replace(tmp, OUT)

sync_sockets()
save()

try:
    while True:
        now = time.time()
        if now - last_sync >= 2:
            sync_sockets()
            last_sync = now

        for key, _ in sel.select(timeout=0.5):
            try:
                payload = key.fileobj.recv(4096)
                data = json.loads(payload.decode("utf-8", errors="ignore"))
                lv = data.get("audiolevels", {})
                dc = data.get("driftcompensation", {})

                latest[str(key.data)] = {
                    "left": int(lv.get("left", 0) or 0),
                    "right": int(lv.get("right", 0) or 0),
                    "underruns": int(dc.get("underruns", 0) or 0),
                    "overruns": int(dc.get("overruns", 0) or 0),
                    "updated": time.time(),
                }
                save()
            except Exception:
                pass
finally:
    for idx in list(sockets):
        remove_socket(idx)
