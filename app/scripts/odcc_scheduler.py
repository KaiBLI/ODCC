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
changes due at once are staged and applied as one reconfiguration. Each encoder follows the
size its sub-channel has in the mux: its bitrate file is written once the mux has switched (so
an encoder starting meanwhile still matches the mux), and a running encoder whose bitrate (read
from its command line in /proc) differs from its sub-channel's is restarted, whatever the cause:
a switch, a mux restart, or an encoder that restarted itself at the wrong moment. And a service with "drop from
the ensemble while off air" ticked is dropped from the ensemble while off air (set srv_radioN
dropped 1, ODR-DynamicDabMux 4779af2 or later): out of the service list, its sub-channel out of
the multiplex and its CU free. The order follows the mux's:
  * off air: input disabled, encoder stopped, then dropped;
  * on air: its sub-channel resized to its slot's if one runs (free while dropped), restored
    (dropped 0, refused if it doesn't fit in 864 CU), and once the mux reports it restored, its
    encoder started and its input enabled.
These services start dropped (dabmux.conf), so after a mux restart the on-air ones are restored
at the next check.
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
from core.dabmux import hide_module_name, subchannel_name  # noqa: E402
from core.dabmux_rc import RemoteControl  # noqa: E402
from core.ensembles import mux_name, mux_ports  # noqa: E402
from core.ensembles import program_name as mux_program  # noqa: E402
from core.project import read_project, service_number  # noqa: E402
from core.reconfig import (  # noqa: E402
    Size, apply_argument, audio_size, bitrate_file, describe_size, drops, dynamic_bitrate,
    reconfig_enabled, size_at, size_reason, stage_value, start_size, switch_timeout,
)
from core.schedule import is_on_air, is_scheduled, status  # noqa: E402

RUNNING = {"RUNNING", "STARTING", "BACKOFF"}
RECONFIG_RETRY = 60    # seconds before trying a reconfiguration again after a failure
LOST_APPLY = 5         # seconds a requested reconfiguration may take to show up as pending
RESTORE_WAIT = 1.0     # seconds to wait for a restore to apply (the mux: within 480 ms)
RESTORE_POLL = 0.2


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


def encoder_bitrate(pid):
    """The -b a running encoder was started with, from /proc/<pid>/cmdline; None if unknown.
    The supervisor pid is odr-audioenc itself (sh -c exec) or the limiter wrapper, whose
    arguments hold the encoder's."""
    try:
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return None
    for i in range(len(args) - 2, -1, -1):
        if args[i] == b"-b":
            try:
                return int(args[i + 1])
            except ValueError:
                return None
    return None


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
        # radio number -> bitrate its running encoder must be restarted at: the fallback for
        # when its running bitrate can't be read from /proc.
        self.restart = {int(k): int(v) for k, v in (saved.get("encoder_restart") or {}).items()}
        self.retry_at = {}
        self.encoder_retry = {}   # radio number -> monotonic time before which no restart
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

    def tick(self, mux, rows, pid, states, mono, now, pids=None):
        """Returns {number: {"size", "target", "reason"}} for the services of this ensemble."""
        name = mux_name(mux)
        if not reconfig_enabled(mux) or pid is None:
            self.muxes.pop(name, None)
            return {}
        st = self.muxes.get(name)
        if not st or st["pid"] != pid:
            st = {"pid": pid, "sizes": {subchannel_name(s): start_size(mux, s) for _, s, _ in rows},
                  "pending": None}
            self.muxes[name] = st
            log(f"{name}: mux running as pid {pid}; sub-channels at their start sizes")
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                if st["pending"]:
                    self.poll(name, mux, st, rc)
                if not st["pending"] and mono >= self.retry_at.get(name, 0):
                    self.start(name, mux, rows, st, rc, mono, now)
        except Exception as e:
            self._error(name, f"remote control: {e}")
        self.sync_encoders(mux, rows, st, states, pids or {}, mono)
        report = {}
        for number, s, _ in rows:
            have = st["sizes"].get(subchannel_name(s))
            want = size_at(mux, s, now)
            report[number] = {"size": describe_size(have) if have else None,
                              "target": describe_size(want) if want else "dropped",
                              "reason": size_reason(mux, s, now)}
        return report

    def settled(self, mux, service, now):
        """True if the service's sub-channel has its on-air size now, with nothing pending: it
        can be restored at the size it is to have."""
        st = self.muxes.get(mux_name(mux))
        return bool(st and not st["pending"]
                    and st["sizes"].get(subchannel_name(service)) == audio_size(service, now))

    def resizing(self, mux, service):
        """True while a switch of the service's sub-channel is pending."""
        st = self.muxes.get(mux_name(mux))
        return bool(st and st["pending"] and subchannel_name(service) in st["pending"]["target"])

    def sync_encoders(self, mux, rows, st, states, pids, mono):
        """Keep every encoder at its sub-channel's size in the mux now: write its bitrate file,
        and restart it if it runs at another bitrate (not while its sub-channel is switching)."""
        pending = (st["pending"] or {}).get("target") or {}
        for number, s, _ in rows:
            prog = program_name(number)
            sub = subchannel_name(s)
            size = st["sizes"].get(sub)
            if not dynamic_bitrate(mux, s) or size is None:
                self.restart.pop(number, None)
                continue
            want = size.bitrate
            path = bitrate_file(number)
            # Without a file the encoder starts at the service's normal bitrate.
            have = read_bitrate(path) or int(s.get("bitrate") or 0)
            if have != want or not path.exists():
                try:
                    write_bitrate(path, want)
                except OSError as e:
                    log(f"radio{number}: cannot write {path}: {e}")
                    continue
                if have != want:
                    log(f"radio{number}: encoder bitrate {have} -> {want} kbps")
                    if states.get(prog) in RUNNING:
                        self.restart[number] = want
            if states.get(prog) not in RUNNING:
                self.restart.pop(number, None)   # it starts at the file's bitrate
                continue
            if sub in pending:
                continue                         # about to change: wait for the switch
            running = encoder_bitrate(pids[prog]) if prog in pids else None
            if running == want:
                self.restart.pop(number, None)
                continue
            if running is not None:
                why = f"encoder at {running} kbps, sub-channel at {want} kbps"
            elif self.restart.get(number) == want:
                why = f"bitrate now {want} kbps"
            else:
                continue
            if mono < self.encoder_retry.get(number, 0):
                continue
            self.encoder_retry[number] = mono + RETRY_AFTER
            self.restart.pop(number, None)
            log(f"radio{number}: {why}: restart: {supervisorctl('restart', prog)}")

    def start(self, name, mux, rows, st, rc, mono, now):
        # A dropped sub-channel (None) keeps its size until it goes on air: it is resized then,
        # before it is restored, which costs no CU while it is out of the ensemble.
        want = {subchannel_name(s): size for _, s, _ in rows
                for size in [size_at(mux, s, now)] if size is not None}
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
        self.last_dropped = {}     # number -> dropped state last logged, to log once
        self.drop_errors = {}      # number -> last error, to log it once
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

    def _drop_log(self, mux, number, service, dropped, note=""):
        if self.last_dropped.get(number) != dropped:
            log(f"{mux_name(mux)}: radio{number} {service.get('name')}: "
                + ("dropped from the ensemble" if dropped else "restored to the ensemble")
                + f" ({hide_module_name(service)}){note}")
        self.last_dropped[number] = dropped
        self.drop_errors.pop(number, None)

    def _drop_error(self, mux, number, what, e):
        if self.drop_errors.get(number) != str(e):
            log(f"{mux_name(mux)}: radio{number}: cannot {what}: {e}")
        self.drop_errors[number] = str(e)

    def restore(self, mux, rows, now):
        """ODR-DynamicDabMux only: restore the on-air services that drop while off air. Returns
        {number: still dropped (True/False), or None if unknown}. Only True holds the encoder and
        input back: None means the mux couldn't say (a build without `dropped`, which never drops
        a service), and then the service is in the ensemble."""
        found = {}
        todo = [(n, s) for n, s, on_air in rows if on_air and drops(mux, s)]
        if not todo:
            return found
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                for number, service in todo:
                    module = hide_module_name(service)
                    try:
                        dropped = rc.service_dropped(module)
                    except Exception as e:
                        found[number] = None
                        self._drop_error(mux, number, f"restore {module}", e)
                        continue
                    found[number] = dropped
                    if not dropped:
                        self._drop_log(mux, number, service, False)
                        continue
                    if not self.reconfig.settled(mux, service, now):
                        continue          # resized first: the next check restores it
                    try:
                        rc.set_service_dropped(module, False)
                        deadline = time.monotonic() + RESTORE_WAIT
                        while rc.service_dropped(module) and time.monotonic() < deadline:
                            time.sleep(RESTORE_POLL)
                        found[number] = rc.service_dropped(module)
                    except Exception as e:      # refused: doesn't fit, or an announce pending
                        self._drop_error(mux, number, f"restore {module}", e)
                        continue
                    if not found[number]:
                        self._drop_log(mux, number, service, False)
        except Exception:
            pass       # unreachable: inputs() logs it
        return found

    def drop(self, mux, rows):
        """ODR-DynamicDabMux only: drop the off-air services that drop while off air. Repeated
        every check (the mux replies ok to a repeat), so a refusal while an announced
        reconfiguration is pending is retried. Returns {number: dropped, or None if unknown}."""
        found = {}
        todo = [(n, s) for n, s, on_air in rows if not on_air and drops(mux, s)]
        if not todo:
            return found
        try:
            with RemoteControl(mux_ports(mux)["telnet"]) as rc:
                for number, service in todo:
                    module = hide_module_name(service)
                    try:
                        if not rc.service_dropped(module):
                            rc.set_service_dropped(module, True)    # applied within 480 ms
                        found[number] = True
                        self._drop_log(mux, number, service, True)
                    except Exception as e:
                        found[number] = None
                        self._drop_error(mux, number, f"drop {module}", e)
        except Exception:
            pass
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
            # Sizes first: a service going on air grows before its encoder starts below; while
            # its sub-channel is switching the encoder waits, so it starts at the new size.
            sizes = self.reconfig.tick(mux, rows, pids.get(mux_program(mux)), states, mono, now, pids)
            for number, service, on_air in rows:
                if self.last_on_air.get(number) != on_air:
                    log(f"radio{number} {service.get('name')}: {status(service, now)['text']}")
                    self.last_on_air[number] = on_air
            # On air: a dropped service is restored first, and its encoder and input wait until
            # the mux has restored it; then the encoder, so audio is coming when the input opens.
            # Off air: the input, then the encoder, then dropped.
            dropped = self.restore(mux, rows, now)
            waiting = {n for n, _, on_air in rows if on_air and dropped.get(n) is True}
            ready = [r for r in rows if r[0] not in waiting]
            for number, service, on_air in ready:
                if on_air and not self.reconfig.resizing(mux, service):
                    self.encoder(number, service, on_air, states, mono)
            enabled = self.inputs(mux, ready)
            for number, service, on_air in ready:
                if not on_air:
                    self.encoder(number, service, on_air, states, mono)
            dropped.update(self.drop(mux, rows))
            for number, service, on_air in rows:
                report[str(number)] = {
                    "on_air": on_air,
                    "input_enabled": enabled.get(number),
                    **({"dropped": dropped[number]} if number in dropped else {}),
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
