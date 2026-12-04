#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import time
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
DABMUX_CONF = Path("/home/odr/config/dabmux.conf")
LOG = APP / "logs/odcc-mux-sync.log"

sys.path.insert(0, str(APP))
from core.dabmux import generate_dabmux
from core.codec_rules import InvalidServicesError, require_valid_services

def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def run(*args):
    return subprocess.run(list(args), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".odcc-sync.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o664)
    os.replace(tmp, path)

def is_subsequence(short, full):
    it = iter(full)
    return all(any(c == x for x in it) for c in short)

def derive_short(full):
    return full[:8]

def repair_labels(project):
    changed = []
    muxes = project.get("multiplexes") or []
    if not muxes:
        raise RuntimeError("project.json bevat geen multiplex")
    mux = muxes[0]

    label = str(mux.get("label") or "OpenDAB").strip()[:16]
    if mux.get("label") != label:
        mux["label"] = label
        changed.append("ensemble label -> %r" % label)

    short = str(mux.get("shortlabel") or "")
    if not (1 <= len(short) <= 8 and is_subsequence(short, label)):
        fixed = derive_short(label)
        mux["shortlabel"] = fixed
        changed.append("ensemble shortlabel %r -> %r" % (short, fixed))

    for i, s in enumerate(mux.get("services", []), 1):
        full = str(s.get("name") or ("Service%d" % i)).strip()[:16]
        if s.get("name") != full:
            s["name"] = full
            changed.append("service%d label -> %r" % (i, full))

        short = str(s.get("shortlabel") or "")
        if not (1 <= len(short) <= 8 and is_subsequence(short, full)):
            fixed = derive_short(full)
            s["shortlabel"] = fixed
            changed.append("service%d shortlabel %r -> %r" % (i, short, fixed))

    return changed

def validate_unique(project):
    mux = project["multiplexes"][0]
    ids, ports = set(), set()
    for i, s in enumerate(mux.get("services", []), 1):
        sid = str(s.get("service_id") or "")
        port = int(s.get("zmq_port", 9000+i))
        if sid in ids:
            raise RuntimeError("duplicate service_id: %s" % sid)
        if port in ports:
            raise RuntimeError("duplicate ZMQ port: %s" % port)
        ids.add(sid)
        ports.add(port)

def save_project(project, original):
    new = json.dumps(project, indent=4, ensure_ascii=False) + "\n"
    if new != original:
        tmp = PROJECT.with_name(PROJECT.name + ".muxsync.tmp")
        tmp.write_text(new, encoding="utf-8")
        os.chmod(tmp, 0o664)
        os.replace(tmp, PROJECT)

def sync_once():
    original = PROJECT.read_text(encoding="utf-8")
    project = json.loads(original)
    fixes = repair_labels(project)
    validate_unique(project)

    for f in fixes:
        log("LABEL FIX: " + f)

    save_project(project, original)

    # Raises InvalidServicesError before dabmux.conf is touched or the mux restarted.
    require_valid_services(project)

    mux = project["multiplexes"][0]
    conf = generate_dabmux(mux)
    current = DABMUX_CONF.read_text(errors="ignore") if DABMUX_CONF.exists() else ""
    changed = current != conf

    if changed:
        atomic_write(DABMUX_CONF, conf)
        log("dabmux.conf bijgewerkt vanuit project.json (%d services)" % len(mux.get("services", [])))
    else:
        log("dabmux.conf is al gelijk aan project.json")

    return changed, len(mux.get("services", []))

def restart_mux():
    p = run("/usr/bin/supervisorctl", "restart", "odr-dabmux")
    log("odr-dabmux restart: " + p.stdout.strip())

def signature():
    try:
        st = PROJECT.stat()
        return st.st_mtime_ns, st.st_size
    except Exception:
        return None

def main():
    log("ODCC v0.32 Mux Sync gestart")
    last = None
    while True:
        sig = signature()
        if sig and sig != last:
            try:
                changed, count = sync_once()
                last = signature()
                if changed:
                    restart_mux()
                log("SYNC OK: %d services" % count)
            except InvalidServicesError as e:
                # Logged once: wait for the next project.json change instead of retrying every 2 s.
                last = signature()
                for line in e.errors:
                    log("INVALID: " + line)
                log("SYNC REFUSED: %d invalid service(s); dabmux.conf kept" % len(e.errors))
            except Exception as e:
                log("SYNC FOUT: %r" % e)
        time.sleep(2)

if __name__ == "__main__":
    main()
