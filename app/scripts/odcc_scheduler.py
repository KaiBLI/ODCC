#!/usr/bin/env python3
"""Put services and secondary components on and off air by their schedules.

Every few seconds, for every service of every ensemble:
  * its subchannel's input in ODR-DabMux is enabled while on air and disabled while off air,
    over the mux's remote control (core/dabmux_rc.py). The service stays in the ensemble,
    so radios keep finding it; tuned to while off air, it carries no audio.
  * a scheduled service's encoder runs while on air and is stopped while off air.

It enforces the state rather than reacting to switch times, so it also puts things right
after a mux restart (ODR-DabMux starts every input enabled), a scheduler restart, or someone
pressing Start All. A service changed back to 24/7 has its input re-enabled and, if this
daemon stopped its encoder, the encoder started again.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
STATE = APP / "config/scheduler-state.json"
LOG = APP / "logs/odcc-scheduler.log"
TICK = 5               # seconds between checks
RETRY_AFTER = 30       # don't start/stop the same encoder again sooner than this

sys.path.insert(0, str(APP))
from core.audioenc_config import parse_status, program_name  # noqa: E402
from core.dabmux import subchannel_name  # noqa: E402
from core.dabmux_rc import RemoteControl  # noqa: E402
from core.ensembles import mux_name, mux_ports  # noqa: E402
from core.project import read_project, service_number  # noqa: E402
from core.schedule import is_on_air, is_scheduled, status  # noqa: E402

RUNNING = {"RUNNING", "STARTING", "BACKOFF"}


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


def plan(project, now=None):
    """[(mux, [(number, service, on_air)])] for every numbered service."""
    out = []
    for mux in project.get("multiplexes") or []:
        rows = [(service_number(s), s, is_on_air(s, now)) for s in mux.get("services") or []]
        out.append((mux, [r for r in rows if r[0]]))
    return out


class Scheduler:
    def __init__(self):
        self.sig = None
        self.project = None
        self.last_action = {}      # number -> monotonic time of the last start/stop
        self.last_on_air = {}      # number -> bool, to log switches once
        self.rc_errors = {}        # mux name -> last error, to log it once
        self.stopped = set()       # numbers whose encoder this daemon stopped
        self.state = {}
        try:
            self.stopped = set(json.loads(STATE.read_text()).get("stopped_by_scheduler", []))
        except (OSError, ValueError):
            pass

    def reload(self):
        try:
            st = PROJECT.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return
        if sig == self.sig:
            return
        try:
            self.project = read_project(PROJECT)
            self.sig = sig
        except Exception as e:
            log(f"PROJECT ERROR: {e!r}")

    def inputs(self, mux, rows):
        """Enable/disable each service's input. Returns {number: enabled or None (unknown)}."""
        name = mux_name(mux)
        found = {}
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                for number, service, on_air in rows:
                    sub = subchannel_name(service)
                    try:
                        enabled = rc.input_enabled(sub)
                        if enabled != on_air:
                            rc.set_input_enabled(sub, on_air)
                            log(f"{name}: radio{number} {service.get('name')}: input "
                                f"{'enabled' if on_air else 'disabled'} ({sub})")
                            enabled = on_air
                        found[number] = enabled
                    except Exception as e:
                        found[number] = None
                        log(f"{name}: radio{number}: cannot switch {sub}: {e}")
            if self.rc_errors.pop(name, None):
                log(f"{name}: remote control reachable again")
        except Exception as e:
            if self.rc_errors.get(name) != str(e):
                log(f"{name}: remote control unreachable ({e}); retrying")
            self.rc_errors[name] = str(e)
        return found

    def encoder(self, number, service, on_air, states, mono):
        """Start or stop the encoder to match. Returns its supervisor state."""
        prog = program_name(number)
        state = states.get(prog)
        if state is None:
            return "NOT DEPLOYED"
        if mono - self.last_action.get(number, -RETRY_AFTER) < RETRY_AFTER:
            return state
        if is_scheduled(service):
            want_running = on_air
        elif number in self.stopped:
            want_running = True   # back to 24/7: undo our own stop
        else:
            return state          # 24/7 and not ours: leave it to the operator
        if want_running and state not in RUNNING:
            self.last_action[number] = mono
            log(f"radio{number}: {supervisorctl('start', prog)}")
            self.stopped.discard(number)
        elif not want_running and state in RUNNING:
            self.last_action[number] = mono
            log(f"radio{number}: {supervisorctl('stop', prog)}")
            self.stopped.add(number)
        elif want_running:
            self.stopped.discard(number)
        return state

    def tick(self):
        self.reload()
        if not self.project:
            return
        mono = time.monotonic()
        now = datetime.now()
        states = parse_status(supervisorctl("status"))
        report = {}
        for mux, rows in plan(self.project, now):
            for number, service, on_air in rows:
                if self.last_on_air.get(number) != on_air:
                    log(f"radio{number} {service.get('name')}: {status(service, now)['text']}")
                    self.last_on_air[number] = on_air
            # On air: encoder first, so audio is coming when the input opens.
            # Off air: input first, then the encoder.
            for number, service, on_air in rows:
                if on_air:
                    self.encoder(number, service, on_air, states, mono)
            enabled = self.inputs(mux, rows)
            for number, service, on_air in rows:
                if not on_air:
                    self.encoder(number, service, on_air, states, mono)
                report[str(number)] = {
                    "on_air": on_air,
                    "input_enabled": enabled.get(number),
                    "encoder": states.get(program_name(number), "NOT DEPLOYED"),
                    "status": status(service, now)["text"],
                }
        self.save_state(report)

    def save_state(self, report):
        state = {"updated": int(time.time()), "services": report,
                 "stopped_by_scheduler": sorted(self.stopped)}
        try:
            tmp = STATE.with_name(STATE.name + ".tmp")
            tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
            os.replace(tmp, STATE)
        except OSError as e:
            log(f"STATE ERROR: {e!r}")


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
