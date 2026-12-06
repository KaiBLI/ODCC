#!/usr/bin/env python3
"""Start a scheduled component's encoder on the right input for the time of day.

ODCC runs a scheduled secondary component's encoder through this wrapper:

    odcc_schedule_exec.py --radio N [--stream-key] -- <encoder command>

The encoder command is the usual one, with the component's live source as input (and the
limiter wrapper in front of it, if that is on). While the component is on air the command
runs as it is; while it is off air, the live input is swapped for the component's fallback
stream. Either way this process becomes the encoder (exec), so supervisor manages it as
before. odcc-scheduler restarts the encoder when the schedule switches, and this wrapper
picks the input again.

The choice is written to /home/odr/pad/radioN/schedule_state.txt ("on-air" or "off-air"),
which odcc-scheduler reads to see which input a running encoder has.
"""
import os
import sys
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
PADROOT = Path("/home/odr/pad")
ENCODER = "/usr/bin/odr-audioenc"
VLC_CACHE = "3000"

sys.path.insert(0, str(APP))


def log(msg):
    print(f"odcc-schedule: {msg}", file=sys.stderr, flush=True)


def _pop_pair(args, flag, start):
    """Remove `flag value` at or after start; return the value, or None."""
    for i in range(start, len(args) - 1):
        if args[i] == flag:
            value = args[i + 1]
            del args[i:i + 2]
            return value
    return None


def replace_input(cmd, url, cache=VLC_CACHE):
    """The command with its input (-v URL [-C n], or -i FILE [-f fmt]) replaced by stream `url`."""
    cmd = list(cmd)
    try:
        enc = cmd.index(ENCODER)
    except ValueError:
        raise ValueError(f"no {ENCODER} in the command")
    for i in range(enc + 1, len(cmd)):
        if cmd[i] in ("-v", "-i"):
            at = i
            break
    else:
        raise ValueError("the encoder command has no -v or -i input")
    if cmd[at] == "-v":
        _pop_pair(cmd, "-v", at)
        _pop_pair(cmd, "-C", enc + 1)
    else:
        _pop_pair(cmd, "-i", at)
        _pop_pair(cmd, "-f", enc + 1)
    cmd[at:at] = ["-v", url, "-C", cache]
    return cmd


def with_stream_key(cmd):
    """The command with a fresh Bauer stream key on its -v URL."""
    from core.audioenc_config import stream_key_url
    cmd = list(cmd)
    enc = cmd.index(ENCODER)
    for i in range(enc + 1, len(cmd) - 1):
        if cmd[i] == "-v":
            cmd[i + 1] = stream_key_url(cmd[i + 1])
            break
    return cmd


def choose(cmd, service, stream_key, now=None):
    """(command to run, "on-air" or "off-air")."""
    from core.schedule import is_on_air
    if service is None or is_on_air(service, now):
        return (with_stream_key(cmd) if stream_key else cmd), "on-air"
    fallback = str(service.get("fallback_url") or "").strip()
    if not fallback:
        log("off air, but no fallback stream is set: carrying the live source")
        return (with_stream_key(cmd) if stream_key else cmd), "on-air"
    return replace_input(cmd, fallback), "off-air"


def find_service(number):
    from core.project import read_project, service_number
    project = read_project(PROJECT)
    for mux in project.get("multiplexes") or []:
        for service in mux.get("services") or []:
            if service_number(service) == number:
                return service
    return None


def write_state(number, state):
    d = PADROOT / f"radio{number}"
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "schedule_state.txt.tmp"
        tmp.write_text(state + "\n", encoding="utf-8")
        os.replace(tmp, d / "schedule_state.txt")
    except OSError as e:
        log(f"cannot write the schedule state: {e!r}")


def main(argv):
    if "--" not in argv or len(argv) < 4 or argv[0] != "--radio":
        log("usage: odcc_schedule_exec.py --radio N [--stream-key] -- <encoder command>")
        return 2
    sep = argv.index("--")
    opts, cmd = argv[:sep], argv[sep + 1:]
    number = int(opts[1])
    stream_key = "--stream-key" in opts

    try:
        service = find_service(number)
        if service is None:
            log(f"radio{number} is not in the project: carrying the live source")
        cmd, state = choose(cmd, service, stream_key)
    except Exception as e:
        # Never leave the subchannel without audio because the schedule couldn't be read.
        log(f"cannot apply the schedule ({e!r}): carrying the live source")
        state = "on-air"
    log(f"radio{number}: {state}")
    write_state(number, state)
    os.execv(cmd[0], cmd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
