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

In an ensemble with runtime reconfiguration on (ODR-DynamicDabMux, see core/reconfig.py), it
also keeps every sub-channel at its scheduled size: bitrate slots and off-air sizes. All the
changes due at once are staged and applied as one reconfiguration; once the mux has switched,
encoders whose bitrate changed are restarted at the new one. And off air, a service is dropped
from the service list (set srv_radioN hidden 1) and put back on air, so radios don't list it
while it has nothing to play. ODR-DynamicDabMux starts every service listed, so after a mux
restart the off-air ones are hidden again at the next check.
"""
import json
import os
import re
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
from core.components import primaries, primary_number  # noqa: E402
from core.dabmux import service_module_name, subchannel_name  # noqa: E402
from core.dabmux_rc import RemoteControl  # noqa: E402
from core.ensembles import mux_name, mux_ports  # noqa: E402
from core.ensembles import program_name as mux_program  # noqa: E402
from core.project import read_project, service_number  # noqa: E402
from core.reconfig import (  # noqa: E402
    Size, apply_argument, audio_size, bitrate_file, describe_size, dynamic_bitrate,
    hidden_at, reconfig_enabled, size_at, size_reason, stage_value, start_size, switch_timeout,
)
from core.schedule import is_on_air, is_scheduled, status  # noqa: E402

RUNNING = {"RUNNING", "STARTING", "BACKOFF"}
RECONFIG_RETRY = 60    # seconds before trying a reconfiguration again after a failure
LOST_APPLY = 5         # seconds a requested reconfiguration may take to show up as pending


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


def mux_pids(status_text):
    """{program: pid} for every RUNNING program in `supervisorctl status`."""
    out = {}
    for line in status_text.splitlines():
        m = re.match(r"^(\S+)\s+RUNNING\s+pid (\d+)", line)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def read_bitrate(path):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def write_bitrate(path, bitrate):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(f"{bitrate}\n")
    os.chmod(tmp, 0o644)   # the encoders run as odr; this daemon as root
    os.replace(tmp, path)


def _size(value):
    return Size(int(value[0]), str(value[1]), int(value[2]))


class Reconfigurator:
    """Keeps each ensemble's sub-channel sizes on schedule (ODR-DynamicDabMux only).

    ODR-DynamicDabMux can't report a sub-channel's size, so this tracks it: the start size
    (dabmux.conf) from each mux start, a new mux pid meaning a restart, then every switch."""

    def __init__(self, saved=None):
        saved = saved or {}
        self.muxes = {}      # mux name -> {"pid", "sizes": {sub: Size}, "pending": {...} or None}
        for name, st in (saved.get("reconfig") or {}).items():
            try:
                pending = st.get("pending")
                if pending:
                    pending = dict(pending, target={k: _size(v) for k, v in pending["target"].items()})
                self.muxes[name] = {"pid": st["pid"],
                                    "sizes": {k: _size(v) for k, v in st["sizes"].items()},
                                    "pending": pending}
            except (KeyError, TypeError, ValueError, IndexError):
                pass
        # radio number -> bitrate its running encoder must be restarted at, once its
        # sub-channel has that bitrate.
        self.restart = {int(k): int(v) for k, v in (saved.get("encoder_restart") or {}).items()}
        self.retry_at = {}
        self.errors = {}

    def busy(self):
        return any(st.get("pending") for st in self.muxes.values())

    def saved(self):
        def sizes(d):
            return {k: list(v) for k, v in d.items()}
        out = {}
        for name, st in self.muxes.items():
            pending = st.get("pending")
            if pending:
                pending = dict(pending, target=sizes(pending["target"]))
            out[name] = {"pid": st["pid"], "sizes": sizes(st["sizes"]), "pending": pending}
        return {"reconfig": out, "encoder_restart": {str(k): v for k, v in self.restart.items()}}

    def _error(self, name, msg):
        if self.errors.get(name) != msg:
            log(f"{name}: reconfiguration: {msg}")
        self.errors[name] = msg

    def tick(self, mux, rows, pid, states, mono, now):
        """Returns {number: {"size", "target", "reason"}} for the services of this ensemble."""
        name = mux_name(mux)
        if not reconfig_enabled(mux) or pid is None:
            self.muxes.pop(name, None)
            return {}
        st = self.muxes.get(name)
        if not st or st["pid"] != pid:
            st = {"pid": pid, "sizes": {subchannel_name(s): start_size(s) for _, s, _ in rows},
                  "pending": None}
            self.muxes[name] = st
            log(f"{name}: mux running as pid {pid}; sub-channels at their start sizes")
        self.update_bitrates(mux, rows, states, now)
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                if st["pending"]:
                    self.poll(name, mux, st, rc)
                if not st["pending"] and mono >= self.retry_at.get(name, 0):
                    self.start(name, mux, rows, st, rc, mono, now)
        except Exception as e:
            self._error(name, f"remote control: {e}")
        self.restart_encoders(rows, st, states)
        report = {}
        for number, s, _ in rows:
            have = st["sizes"].get(subchannel_name(s))
            report[number] = {"size": describe_size(have) if have else None,
                              "target": describe_size(size_at(s, now)),
                              "reason": size_reason(s, now)}
        return report

    def update_bitrates(self, mux, rows, states, now):
        """Write each encoder's bitrate file; a running encoder is restarted after the switch."""
        for number, s, _ in rows:
            if not dynamic_bitrate(mux, s):
                self.restart.pop(number, None)
                continue
            want = audio_size(s, now).bitrate
            path = bitrate_file(number)
            # Without a file the encoder runs at the service's normal bitrate.
            have = read_bitrate(path) or int(s.get("bitrate") or 0)
            if have == want and path.exists():
                continue
            try:
                write_bitrate(path, want)
            except OSError as e:
                log(f"radio{number}: cannot write {path}: {e}")
                continue
            if have != want:
                log(f"radio{number}: encoder bitrate {have} -> {want} kbps")
                if states.get(program_name(number)) in RUNNING:
                    self.restart[number] = want

    def start(self, name, mux, rows, st, rc, mono, now):
        want = {subchannel_name(s): size_at(s, now) for _, s, _ in rows}
        diff = {sub: size for sub, size in want.items() if st["sizes"].get(sub) != size}
        if not diff:
            self.errors.pop(name, None)
            return
        try:
            rc.set("mux", "reconfig_clear", 1)
            for sub, size in diff.items():
                rc.set("mux", "reconfig_stage", stage_value(sub, size))
            before = rc.get("mux", "reconfig_state").partition("; last: ")[2]
            rc.set("mux", "reconfig_apply", apply_argument(mux))
        except Exception as e:
            try:
                rc.set("mux", "reconfig_clear", 1)
            except Exception:
                pass
            self.retry_at[name] = mono + RECONFIG_RETRY
            self._error(name, f"{e}; retrying in {RECONFIG_RETRY} s")
            return
        self.errors.pop(name, None)
        st["pending"] = {"target": diff, "since": time.time(), "last_before": before}
        log(f"{name}: reconfiguration ({apply_argument(mux)}): "
            + ", ".join(f"{sub} {describe_size(st['sizes'][sub]) if sub in st['sizes'] else '?'}"
                        f" -> {describe_size(size)}" for sub, size in diff.items()))

    def poll(self, name, mux, st, rc):
        pending = st["pending"]
        head, _, last = rc.get("mux", "reconfig_state").partition("; last: ")
        waited = time.time() - pending["since"]
        if head.startswith("idle") and last != pending["last_before"]:
            st["pending"] = None
            if last.startswith("switched"):
                st["sizes"].update(pending["target"])
                log(f"{name}: reconfiguration {last}")
            else:
                self._error(name, f"unexpected result: {last}")
        elif head.startswith("idle") and waited > LOST_APPLY:
            st["pending"] = None
            self._error(name, "the mux dropped the request; trying again")
        elif waited > switch_timeout(mux):
            st["pending"] = None
            self._error(name, f"no switch after {int(waited)} s ({head}); trying again")

    def restart_encoders(self, rows, st, states):
        for number, s, _ in rows:
            want = self.restart.get(number)
            if want is None:
                continue
            prog = program_name(number)
            if states.get(prog) not in RUNNING:
                self.restart.pop(number)     # it starts with the new bitrate when it starts
                continue
            have = st["sizes"].get(subchannel_name(s))
            if have and have.bitrate == want:
                self.restart.pop(number)
                log(f"radio{number}: restart at {want} kbps: {supervisorctl('restart', prog)}")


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
        self.last_hidden = {}      # primary number -> hidden state last asked for, to log once
        self.hide_errors = {}      # primary number -> last error, to log it once
        self.state = {}
        saved = {}
        try:
            saved = json.loads(STATE.read_text())
            self.stopped = set(saved.get("stopped_by_scheduler", []))
        except (OSError, ValueError):
            pass
        self.reconfig = Reconfigurator(saved)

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

    def visibility(self, mux, now, hide):
        """ODR-DynamicDabMux only. hide=True: drop the primary services that should be out of
        the service list; hide=False: put the others back. Returns {primary number: hidden,
        or None if unknown} for the services it looked at."""
        found = {}
        if not reconfig_enabled(mux):
            return found
        name = mux_name(mux)
        todo = [(service_number(p), p) for p in primaries(mux.get("services") or [])]
        todo = [(n, p) for n, p in todo if n and hidden_at(mux, p, now) == hide]
        if not todo:
            return found
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                for number, service in todo:
                    module = service_module_name(service)
                    try:
                        if rc.service_hidden(module) != hide:
                            # Repeated until the mux has applied it (get returns the applied state).
                            rc.set_service_hidden(module, hide)
                        if self.last_hidden.get(number) != hide:
                            log(f"{name}: radio{number} {service.get('name')}: "
                                + ("dropped from the service list" if hide else "back in the service list")
                                + f" ({module})")
                        self.last_hidden[number] = hide
                        self.hide_errors.pop(number, None)
                        found[number] = hide
                    except Exception as e:
                        found[number] = None
                        if self.hide_errors.get(number) != str(e):
                            log(f"{name}: radio{number}: cannot {'hide' if hide else 'show'} {module}: {e}")
                        self.hide_errors[number] = str(e)
        except Exception:
            pass       # unreachable: inputs() logs it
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
        status_text = supervisorctl("status")
        states = parse_status(status_text)
        pids = mux_pids(status_text)
        report = {}
        for mux, rows in plan(self.project, now):
            # Sizes first: a service going on air grows (and its encoder's bitrate file is
            # written) before its encoder starts below.
            sizes = self.reconfig.tick(mux, rows, pids.get(mux_program(mux)), states, mono, now)
            for number, service, on_air in rows:
                if self.last_on_air.get(number) != on_air:
                    log(f"radio{number} {service.get('name')}: {status(service, now)['text']}")
                    self.last_on_air[number] = on_air
            # On air: encoder first, so audio is coming when the input opens, and the service
            # is listed again last. Off air: out of the service list first, then the input,
            # then the encoder.
            for number, service, on_air in rows:
                if on_air:
                    self.encoder(number, service, on_air, states, mono)
            hidden = self.visibility(mux, now, hide=True)
            enabled = self.inputs(mux, rows)
            hidden.update(self.visibility(mux, now, hide=False))
            for number, service, on_air in rows:
                if not on_air:
                    self.encoder(number, service, on_air, states, mono)
                listed_as = primary_number(service) or number
                report[str(number)] = {
                    "on_air": on_air,
                    "input_enabled": enabled.get(number),
                    **({"hidden": hidden[listed_as]} if listed_as in hidden else {}),
                    "encoder": states.get(program_name(number), "NOT DEPLOYED"),
                    "status": status(service, now)["text"],
                    **({"subchannel": sizes[number]} if number in sizes else {}),
                }
        self.save_state(report)

    def save_state(self, report):
        state = {"updated": int(time.time()), "services": report,
                 "stopped_by_scheduler": sorted(self.stopped), **self.reconfig.saved()}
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
        # Every second while a reconfiguration is pending, to restart encoders soon after the switch.
        time.sleep(1 if scheduler.reconfig.busy() else TICK)


if __name__ == "__main__":
    main()
