#!/usr/bin/env python3
"""Switch scheduled secondary components between their live and fallback streams.

Every few seconds, for each component with an on-air schedule, it compares the input the
schedule wants now with the one its encoder started on (schedule_state.txt, written by
tools/odcc_schedule_exec.py) and restarts the encoder when they differ. The wrapper then
starts it on the right input. The component stays in the ensemble all the time, so radios
keep finding it; the metadata engine shows the off-air text while it is off air.
"""
import subprocess
import sys
import time
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
PADROOT = Path("/home/odr/pad")
LOG = APP / "logs/odcc-scheduler.log"
TICK = 5               # seconds between checks
RETRY_AFTER = 60       # don't restart the same encoder again sooner than this

sys.path.insert(0, str(APP))
from core.audioenc_config import program_name  # noqa: E402
from core.project import all_services, read_project, service_number  # noqa: E402
from core.schedule import is_on_air, is_scheduled, status  # noqa: E402


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def supervisorctl(*args):
    r = subprocess.run(["/usr/bin/supervisorctl", *args], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.stdout.strip()


def program_state(name):
    parts = supervisorctl("status", name).split()
    return parts[1] if len(parts) >= 2 and parts[0] == name else None


def wanted_state(service, now=None):
    """The input the encoder should be on: what odcc_schedule_exec.py would pick now."""
    if is_on_air(service, now) or not str(service.get("fallback_url") or "").strip():
        return "on-air"
    return "off-air"


def started_state(number):
    try:
        return (PADROOT / f"radio{number}" / "schedule_state.txt").read_text().strip()
    except OSError:
        return None


class Scheduler:
    def __init__(self):
        self.sig = None
        self.services = []        # [(number, service)] with a schedule
        self.last_restart = {}    # number -> monotonic time
        self.last_wanted = {}     # number -> state, to log switches once

    def reload(self):
        try:
            st = PROJECT.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return
        if sig == self.sig:
            return
        self.sig = sig
        try:
            project = read_project(PROJECT)
        except Exception as e:
            log(f"PROJECT ERROR: {e!r}")
            return
        self.services = [(service_number(s), s) for _, _, s in all_services(project)
                         if is_scheduled(s) and service_number(s)]

    def tick(self):
        self.reload()
        mono = time.monotonic()
        for number, service in self.services:
            wanted = wanted_state(service)
            if self.last_wanted.get(number) != wanted:
                log(f"radio{number} {service.get('name')}: {status(service)['text']}")
                self.last_wanted[number] = wanted
            started = started_state(number)
            if started == wanted:
                continue
            name = program_name(number)
            if program_state(name) != "RUNNING":
                continue  # supervisor starts it later, and the wrapper picks the input then
            if mono - self.last_restart.get(number, -RETRY_AFTER) < RETRY_AFTER:
                continue
            self.last_restart[number] = mono
            log(f"radio{number}: encoder is {started or 'unknown'}, wanted {wanted}: restarting {name}")
            log(f"radio{number}: {supervisorctl('restart', name)}")


def main():
    log("ODCC scheduler started")
    scheduler = Scheduler()
    while True:
        try:
            scheduler.tick()
        except Exception as e:
            log(f"SCHEDULER ERROR: {e!r}")
        time.sleep(TICK)


if __name__ == "__main__":
    main()
