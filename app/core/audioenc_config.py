import re
import shlex
import subprocess
import threading
import time
import urllib.request
from pathlib import Path, PurePosixPath

from . import timeshift
from .codec_rules import dabmode_args, require_valid_services, service_stereo_mode
from .project import all_services, migrate_project, service_number
from .reconfig import bitrate_file, service_numbers_with_dynamic_bitrate
from .schedule import is_scheduled

SUPERVISOR_CONF = Path("/etc/supervisor/conf.d/odcc-audioenc.conf")
TMP_CONF = Path("/tmp/odcc-audioenc.conf")
STREAM_KEY_SCRIPT = "/home/odr/opendab-control-center/tools/odcc_streamkey.sh"

# Bauer (sharp-stream) streams want a valid skey. One is "harvested" from a playlist whose
# stream URLs carry one (radiofeeds.net issues it; it looks like a recent UNIX time, but Bauer
# accepts only the ones radiofeeds hands out); one key works for
# every Bauer stream. Changed on the Settings page: project["bauer"]["harvest_url"].
DEFAULT_HARVEST_URL = "http://www.radiofeeds.net/playlists/bauer.pls?station=kissnational-mp3"
HARVEST_TTL = 300          # seconds the metadata engine reuses a harvested key
# radiofeeds.net leaves the key out for some User-Agents (curl's); tools/odcc_streamkey.sh sends this too.
HARVEST_USER_AGENT = "OpenDAB-Control-Center/0.5"


class StreamKeyError(Exception):
    pass


def harvest_url(project):
    value = str(((project or {}).get("bauer") or {}).get("harvest_url") or "").strip()
    return value or DEFAULT_HARVEST_URL


def parse_skey(text):
    """The first skey value in a playlist, or None."""
    m = re.search(r"skey=([^&\s\"']+)", text or "")
    return m.group(1) if m else None


def fetch_skey(url, timeout=10):
    """Harvest a key now. Raises StreamKeyError."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": HARVEST_USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = r.read(256 * 1024).decode("utf-8", errors="replace")
    except Exception as e:
        raise StreamKeyError(f"cannot fetch {url}: {e}")
    key = parse_skey(text)
    if not key:
        raise StreamKeyError(f"{url} has no skey in it (radiofeeds.net may refuse this address or User-Agent)")
    return key


_keys = {}                 # harvest URL -> (key, monotonic time fetched)
_keys_lock = threading.Lock()


def harvested_key(url, now=None):
    """A key from url, fetched at most every HARVEST_TTL seconds. If a fetch fails the last
    good key is used again; with none, raises StreamKeyError."""
    now = time.monotonic() if now is None else now
    with _keys_lock:
        hit = _keys.get(url)
        if hit and now - hit[1] < HARVEST_TTL:
            return hit[0]
        try:
            key = fetch_skey(url)
        except StreamKeyError:
            if hit:
                _keys[url] = (hit[0], now)     # retry after another TTL
                return hit[0]
            raise
        _keys[url] = (key, now)
        return key


def stream_key_url(url, key):
    """The URL with this Bauer skey, as tools/odcc_streamkey.sh builds it."""
    key = str(key)
    if "skey=" in url:
        return re.sub(r"(skey=)[^&]*", lambda m: m.group(1) + key, url)
    return url + ("&" if "?" in url else "?") + "aw_0_1st.skey=" + key


def is_external(service):
    """True if the service is fed by an encoder outside ODCC, which ODCC doesn't run."""
    return bool((service.get("encoder") or {}).get("external"))


def input_port(service, index):
    """The port the ensemble's ODR-DabMux takes this service's audio on."""
    return int(service.get("zmq_port", 9000 + index))


def output_url(service, index):
    """Where ODCC's own encoder for the service sends its audio: always the service's input."""
    return f"tcp://127.0.0.1:{input_port(service, index)}"


def _source(service):
    enc = service.get("encoder") or {}
    return str(enc.get("source_url") or service.get("source_url") or "").strip()

VLC_SCHEMES = ("http://", "https://", "rtsp://", "mms://", "file://")
LOOP_REPEATS = 65535     # VLC's --input-repeat maximum


def input_kind(source, input_type="", loop=False):
    """How odr-audioenc reads the source: 'stream' (through VLC, -v, in real time), or 'wav' /
    'raw' (the file read directly, -i). A looped file always goes through VLC, which repeats it.
    A plain path to anything but a .wav or .raw file (an .mp2, say) goes through VLC too."""
    typ = str(input_type or "").strip().lower()
    low = source.lower()
    if low.startswith(VLC_SCHEMES) or (loop and source.startswith("/")):
        return "stream"
    if low.endswith(".wav"):
        return "wav"
    if low.endswith(".raw") or typ == "raw":
        return "raw"
    if typ == "wav" or (typ == "file" and not source.startswith("/")):
        return "wav"
    # Anything else goes through VLC (-v): other URLs, and paths to files VLC can decode.
    return "stream"


def vlc_mrl(source):
    """What VLC is given: a plain path becomes a file:/// URL (VLC doesn't take a bare path)."""
    return PurePosixPath(source).as_uri() if source.startswith("/") else source


def loops(source, loop):
    """True if the source is a file (file:///) that VLC should play on repeat."""
    return bool(loop) and vlc_mrl(source).lower().startswith("file://")


def vlc_args(source, cache, loop=False):
    """odr-audioenc's VLC input: -v <MRL> -C <cache ms>, and -L --input-repeat for a loop."""
    args = ["-v", vlc_mrl(source), "-C", str(cache)]
    if loops(source, loop):
        args += ["-L", f"--input-repeat={LOOP_REPEATS}"]
    return args


def encoder_defaults(service, index):
    """index is the service's permanent number (radioN), not its position."""
    enc = service.get("encoder") or {}
    source = _source(service)
    loop = bool(enc.get("loop", False))
    typ = input_kind(source, enc.get("input_type"), loop)

    return {
        "source_url": source,
        "bitrate": int(enc.get("bitrate") or service.get("bitrate", 96)),
        "channels": int(enc.get("channels") or service.get("channels", 2)),
        "stereo_mode": service_stereo_mode(service),
        "sample_rate": int(enc.get("sample_rate") or service.get("sample_rate", 48000)),
        # Never taken from the stored config: an output that misses the input is no use.
        "output_url": output_url(service, index),
        "input_type": typ,
        "codec": str(enc.get("codec") or service.get("codec") or "aacplus").strip().lower(),
        "vlc_cache": int(enc.get("vlc_cache", 3000)),
        "stats_socket": f"/tmp/odcc-audioenc-radio{index}.stats",
        "pad_socket": f"odcc-pad-radio{index}",
        "autostart": bool(enc.get("autostart", True)),
        "restart_on_fault": bool(enc.get("restart_on_fault", True)),
        "limiter_enabled": bool(enc.get("limiter_enabled", False)),
        # Bauer (sharp-stream) streams want a fresh skey (UNIX timestamp) on every connect.
        "stream_key": bool(enc.get("stream_key", False)) and typ == "stream",
        # Play a file (file:/// or a path) on repeat, through VLC.
        "loop": loop and typ == "stream",
    }

def _codec_args(codec):
    c = str(codec or "aacplus").strip().lower().replace("_", "-")
    if c in ("aacplus", "aac+", "he-aac", "heaac", "sbr"):
        return ["--sbr"]
    if c in ("aaclc", "aac-lc", "lc"):
        return ["--aaclc"]
    if c in ("heaacv2", "he-aac-v2", "he-aacv2", "aac+v2", "ps"):
        return ["--ps"]
    if c in ("mp2", "mpeg", "dab", "mpeg-layer-2", "mpeg2"):
        return ["-a"]
    return []


def audioenc_command(service, index, dynamic_bitrate=False, harvest=DEFAULT_HARVEST_URL):
    """The encoder's supervisor command.

    harvest: where a Bauer stream key is fetched from at each start (stream_key on).

    dynamic_bitrate: take -b from reconfig.bitrate_file(index) at each start (the normal
    bitrate if the file is missing), for a service whose size odcc-scheduler changes."""
    e = encoder_defaults(service, index)
    if not e["source_url"] or is_external(service):
        return None
    if timeshift.active(service):
        # The timeshift process records the source (with the stream key) and plays it to the
        # encoder, live or delayed, from a local address.
        e.update(source_url=timeshift.player_url(index), input_type="stream", stream_key=False)

    cmd = ["/usr/bin/odr-audioenc"]

    if e["input_type"] == "wav":
        cmd += ["-i", e["source_url"], "-f", "wav"]
    elif e["input_type"] == "raw":
        cmd += ["-i", e["source_url"], "-f", "raw"]
    else:
        cmd += vlc_args(e["source_url"], e["vlc_cache"], e["loop"])

    cmd += _codec_args(e.get("codec"))
    cmd += dabmode_args(e.get("codec"), e["channels"], e["stereo_mode"])

    # No -w/-W: the metadata engine is the only writer of dls.txt (it fetches the ICY
    # title itself and rotates it with the station's other DLS lines).
    cmd += [
        "-b", str(e["bitrate"]),
        "-c", str(e["channels"]),
        "-r", str(e["sample_rate"]),
        "-S", e["stats_socket"],
        "-p", "58",
        "-P", e["pad_socket"],
        "-o", e["output_url"],
    ]

    if e["limiter_enabled"]:
        wrapper = "/home/odr/opendab-control-center/tools/odcc_audio_limiter_wrapper.py"
        cmd = ["/usr/bin/python3", wrapper, "--radio", str(index), "--"] + cmd

    # Arguments the shell works out each time supervisor (re)starts the encoder:
    # sh -c 'exec ... -v "$(odcc_streamkey.sh -u URL -H HARVEST)" ... -b "$(cat FILE || echo 128)" ...'
    dynamic = {}
    if e["stream_key"]:
        # Every reconnect gets a freshly harvested key.
        at = cmd.index("-v") + 1
        dynamic[at] = '"$(' + shlex.join(["/bin/bash", STREAM_KEY_SCRIPT, "-u", cmd[at], "-H", harvest]) + ')"'
    if dynamic_bitrate:
        at = cmd.index("-b") + 1
        dynamic[at] = ('"$(cat ' + shlex.quote(bitrate_file(index).as_posix())
                       + ' 2>/dev/null || echo ' + str(e["bitrate"]) + ')"')
    if not dynamic:
        return shlex.join(cmd)
    inner = "exec " + " ".join(dynamic.get(k) or shlex.quote(arg) for k, arg in enumerate(cmd))
    return shlex.join(["/bin/sh", "-c", inner])

def numbered_services(project):
    """(number, service) for every service in every ensemble."""
    migrate_project(project)
    return [(service_number(s), s) for _, _, s in all_services(project)]


def generate_supervisor_config(project):
    lines = [
        "; Auto-generated by OpenDAB Control Center v0.30",
        "; Canonical AudioEnc configuration: source + stats + DLS/PAD",
        ""
    ]

    services = numbered_services(project)   # gives every service its number first
    dynamic = service_numbers_with_dynamic_bitrate(project)
    harvest = harvest_url(project)
    for i, service in services:
        command = audioenc_command(service, i, dynamic_bitrate=i in dynamic, harvest=harvest)
        name = program_name(i)

        if not command:
            why = "an external encoder feeds this service" if is_external(service) else "source_url is empty"
            lines += [
                f"; {name} skipped: {why}",
                ""
            ]
            continue

        e = encoder_defaults(service, i)
        # A scheduled service's encoder is started and stopped by odcc-scheduler, so it
        # doesn't start on its own and then run while the service is off air.
        autostart = e["autostart"] and not is_scheduled(service)
        lines += [
            f"[program:{name}]",
            # supervisor expands %(name)s in its config: a literal % (as in "%3d" in a URL) must be %%.
            f"command={command.replace('%', '%%')}",
            "user=odr",
            f"autostart={'true' if autostart else 'false'}",
            f"autorestart={'true' if e['restart_on_fault'] else 'false'}",
            "startsecs=3",
            "startretries=20",
            "stopasgroup=true",
            "killasgroup=true",
            f"stdout_logfile=/home/odr/opendab-control-center/logs/{name}.log",
            f"stderr_logfile=/home/odr/opendab-control-center/logs/{name}.err",
            ""
        ]
        if timeshift.active(service):
            lines += timeshift_program(i)

    return "\n".join(lines) + "\n"


def timeshift_program(index):
    """The station's timeshift recorder and player. It runs whatever the encoder does (on-air
    hours, Stop All), so the recording keeps growing."""
    name = timeshift.program_name(index)
    return [
        f"[program:{name}]",
        f"command=/usr/bin/python3 /home/odr/opendab-control-center/scripts/odcc_timeshift.py {index}",
        "directory=/home/odr/opendab-control-center",
        "user=odr",
        "autostart=true",
        "autorestart=true",
        "startsecs=3",
        "startretries=999",
        "stopasgroup=true",
        "killasgroup=true",
        f"stdout_logfile=/home/odr/opendab-control-center/logs/{name}.log",
        f"stderr_logfile=/home/odr/opendab-control-center/logs/{name}.err",
        "stdout_logfile_maxbytes=5MB",
        "stdout_logfile_backups=2",
        "",
    ]

def deploy_audioenc_supervisor(project):
    # Raises InvalidServicesError, leaving the running config alone, if any service is invalid.
    require_valid_services(project)
    conf = generate_supervisor_config(project)
    TMP_CONF.write_text(conf)

    # check_output keeps the command's message, so a failure (sudo refused, supervisor down)
    # can be shown on the page instead of becoming a bare server error.
    for cmd in (
        ["sudo", "-n", "install", "-m", "0644", str(TMP_CONF), str(SUPERVISOR_CONF)],
        ["sudo", "-n", "supervisorctl", "reread"],
        ["sudo", "-n", "supervisorctl", "update"],
    ):
        subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT)
    return conf


def program_name(index):
    return f"odcc-audioenc-radio{index}"


def parse_status(text):
    """{program name: state} from `supervisorctl status` output, e.g. {"odcc-audioenc-radio1": "RUNNING"}."""
    states = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isupper() and parts[1].isalpha():
            states[parts[0]] = parts[1]
    return states


def encoder_states(project, status_text, mux_index=0):
    """What each service's encoder is doing, for the encoders page.

    Returns one dict per service of the ensemble, in order: {"program", "state", "reason"}.
    state is the supervisor state, or EXTERNAL / NO SOURCE / NOT DEPLOYED when there's no program for it.
    """
    states = parse_status(status_text)
    migrate_project(project)
    out = []
    for service in project["multiplexes"][mux_index].get("services", []):
        i = service_number(service)
        e = encoder_defaults(service, i)
        name = program_name(i)
        if is_external(service):
            out.append({"program": name, "state": "EXTERNAL",
                        "reason": "Fed by an encoder outside ODCC, so no program is deployed."})
        elif not e["source_url"]:
            out.append({"program": name, "state": "NO SOURCE", "reason": "No source URL set, so no program is deployed."})
        elif name not in states:
            out.append({"program": name, "state": "NOT DEPLOYED", "reason": "Not in supervisor yet: press Deploy AudioEnc Config."})
        else:
            state = states[name]
            reason = ""
            if state == "STOPPED" and is_scheduled(service):
                reason = "Scheduled service: the scheduler starts this encoder when the service goes on air."
            elif state == "STOPPED" and not e["autostart"]:
                reason = "Auto start is disabled for this encoder: use Start All, or enable Auto start."
            elif state in ("FATAL", "BACKOFF", "EXITED"):
                reason = f"Keeps failing: see logs/{name}.err."
            out.append({"program": name, "state": state, "reason": reason})
    return out


def deploy_summary(project, status_text):
    """One-line result of a deploy, naming encoders that won't be producing audio and why."""
    rows = [r for k in range(len(project.get("multiplexes") or []))
            for r in encoder_states(project, status_text, k)]
    deployed = [r for r in rows if r["state"] not in ("NO SOURCE", "EXTERNAL")]
    parts = [f"Deployed {len(deployed)} encoder program(s)."]
    for label, match in (
        ("Running", lambda r: r["state"] in ("RUNNING", "STARTING")),
        ("Stopped, auto start disabled (use Start All)", lambda r: r["state"] == "STOPPED"),
        ("Failing", lambda r: r["state"] in ("FATAL", "BACKOFF", "EXITED")),
        ("Skipped, no source URL", lambda r: r["state"] == "NO SOURCE"),
        ("External encoder", lambda r: r["state"] == "EXTERNAL"),
    ):
        names = [r["program"].replace("odcc-audioenc-", "") for r in rows if match(r)]
        if names:
            parts.append(f"{label}: {', '.join(names)}.")
    return " ".join(parts)

def supervisor_status_text():
    try:
        return subprocess.check_output(
            ["sudo", "-n", "supervisorctl", "status"],
            text=True,
            stderr=subprocess.STDOUT
        )
    except subprocess.CalledProcessError as e:
        # supervisorctl status exits 3 when any program isn't RUNNING. The output is
        # still the full status table, and it's exactly what we need to see then.
        return e.output or str(e)
    except Exception as e:
        return str(e)

def action_all(action):
    if action not in {"start", "stop", "restart"}:
        return "Unsupported action"

    status = supervisor_status_text()
    names = []

    for line in status.splitlines():
        parts = line.split()
        if parts and parts[0].startswith("odcc-audioenc-radio"):
            names.append(parts[0])

    out = []
    for name in names:
        try:
            out.append(subprocess.check_output(
                ["sudo", "-n", "supervisorctl", action, name],
                text=True,
                stderr=subprocess.STDOUT
            ))
        except subprocess.CalledProcessError as e:
            out.append(e.output)

    return "\n".join(out) if out else "No configured AudioEnc programs."
