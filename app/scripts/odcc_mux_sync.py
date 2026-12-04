#!/usr/bin/env python3
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
LOG = APP / "logs/odcc-mux-sync.log"

sys.path.insert(0, str(APP))
from core import ensembles as ens
from core.dabmux import generate_dabmux
from core.project import migrate_project
from core.codec_rules import describe_invalid, invalid_services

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

def _repair_mux(mux, where):
    changed = []
    label = str(mux.get("label") or "OpenDAB").strip()[:16]
    if mux.get("label") != label:
        mux["label"] = label
        changed.append("%sensemble label -> %r" % (where, label))

    short = str(mux.get("shortlabel") or "")
    if not (1 <= len(short) <= 8 and is_subsequence(short, label)):
        fixed = derive_short(label)
        mux["shortlabel"] = fixed
        changed.append("%sensemble shortlabel %r -> %r" % (where, short, fixed))

    for i, s in enumerate(mux.get("services", []), 1):
        full = str(s.get("name") or ("Service%d" % i)).strip()[:16]
        if s.get("name") != full:
            s["name"] = full
            changed.append("%sservice%d label -> %r" % (where, i, full))

        short = str(s.get("shortlabel") or "")
        if not (1 <= len(short) <= 8 and is_subsequence(short, full)):
            fixed = derive_short(full)
            s["shortlabel"] = fixed
            changed.append("%sservice%d shortlabel %r -> %r" % (where, i, short, fixed))
    return changed

def repair_labels(project):
    muxes = project.get("multiplexes") or []
    if not muxes:
        raise RuntimeError("project.json bevat geen multiplex")
    changed = []
    for mux in muxes:
        where = "%s: " % ens.mux_name(mux) if len(muxes) > 1 else ""
        changed += _repair_mux(mux, where)
    return changed

def save_project(project, original):
    new = json.dumps(project, indent=4, ensure_ascii=False) + "\n"
    if new != original:
        tmp = PROJECT.with_name(PROJECT.name + ".muxsync.tmp")
        tmp.write_text(new, encoding="utf-8")
        os.chmod(tmp, 0o664)
        os.replace(tmp, PROJECT)

def adopt_legacy_conf(project):
    """First sync after the upgrade to one ODR-DabMux per ensemble: the running dabmux.conf
    becomes the first ensemble's dabmux-<id>.conf, so its new program starts with the config
    that was on air even if the project can't be written right now. The old file is left as is."""
    muxes = project.get("multiplexes") or []
    if muxes and ens.LEGACY_CONF.exists() and not ens.conf_path(muxes[0]).exists():
        target = ens.conf_path(muxes[0])
        atomic_write(target, ens.LEGACY_CONF.read_text(errors="ignore"))
        log("%s overgenomen als %s" % (ens.LEGACY_CONF, target))

def write_supervisor_conf(project):
    """Register an odr-dabmux-<id> program for each ensemble that has a config file.

    Returns the programs that supervisor added (and so started) just now."""
    muxes = project.get("multiplexes") or []
    ready = [m for m in muxes if ens.conf_path(m).exists()]
    text = ens.supervisor_config(project, ready)
    changed = False
    if ens.LEGACY_SUPERVISOR_CONF.exists():
        # The old single odr-dabmux program would hold the first ensemble's ports.
        ens.LEGACY_SUPERVISOR_CONF.unlink()
        log("%s verwijderd: vervangen door %s" % (ens.LEGACY_SUPERVISOR_CONF, ens.SUPERVISOR_CONF))
        changed = True
    current = ens.SUPERVISOR_CONF.read_text(errors="ignore") if ens.SUPERVISOR_CONF.exists() else None
    if current != text:
        atomic_write(ens.SUPERVISOR_CONF, text)
        os.chmod(ens.SUPERVISOR_CONF, 0o644)
        changed = True
    if not changed:
        return set()
    before = set(re.findall(r"^\[program:([^\]]+)\]", current or "", re.M))
    log("supervisor reread: " + run("/usr/bin/supervisorctl", "reread").stdout.strip())
    log("supervisor update: " + run("/usr/bin/supervisorctl", "update").stdout.strip())
    return {ens.program_name(m) for m in ready} - before

def sync_once():
    """Write each ensemble's dabmux-<id>.conf and register its odr-dabmux-<id> program.

    Returns (programs whose config changed and that need a restart, number of services,
    invalid services). An ensemble with an invalid service keeps its running config; the
    others are still written. Raises EnsembleConfigError, writing nothing, if names or
    ports clash."""
    original = PROJECT.read_text(encoding="utf-8")
    project = json.loads(original)
    # Service numbers name the dabmux.conf blocks (sub_radioN, ...): make sure every service has one.
    migrate_project(project)
    fixes = repair_labels(project)

    for f in fixes:
        log("LABEL FIX: " + f)

    save_project(project, original)

    ens.require_valid_ensembles(project)
    adopt_legacy_conf(project)

    invalid = invalid_services(project)
    refused = {item["mux"] for item in invalid}
    changed, count = [], 0
    for k, mux in enumerate(project["multiplexes"]):
        path = ens.conf_path(mux)
        if k in refused:
            log("%s niet bijgewerkt: ongeldige service(s)" % path)
            continue
        conf = generate_dabmux(mux)
        count += len(mux.get("services", []))
        current = path.read_text(errors="ignore") if path.exists() else ""
        if current != conf:
            atomic_write(path, conf)
            changed.append(ens.program_name(mux))
            log("%s bijgewerkt vanuit project.json (%d services)" % (path, len(mux.get("services", []))))

    added = write_supervisor_conf(project)
    return [p for p in changed if p not in added], count, invalid

def restart_mux(program):
    p = run("/usr/bin/supervisorctl", "restart", program)
    log(program + " restart: " + p.stdout.strip())

def signature():
    try:
        st = PROJECT.stat()
        return st.st_mtime_ns, st.st_size
    except Exception:
        return None

def main():
    log("ODCC Mux Sync gestart: een ODR-DabMux per ensemble")
    last = None
    while True:
        sig = signature()
        if sig and sig != last:
            try:
                changed, count, invalid = sync_once()
                last = signature()
                for program in changed:
                    restart_mux(program)
                if invalid:
                    # Logged once: wait for the next project.json change instead of retrying every 2 s.
                    for item in invalid:
                        log("INVALID: " + describe_invalid(item))
                    log("SYNC REFUSED: %d invalid service(s); those ensembles keep their running config"
                        % len(invalid))
                else:
                    log("SYNC OK: %d services" % count)
            except ens.EnsembleConfigError as e:
                last = signature()
                for line in e.errors:
                    log("INVALID: " + line)
                log("SYNC REFUSED: ensembles clash; all mux config kept")
            except Exception as e:
                log("SYNC FOUT: %r" % e)
        time.sleep(2)

if __name__ == "__main__":
    main()
