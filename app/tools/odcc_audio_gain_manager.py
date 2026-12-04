#!/usr/bin/env python3
import argparse, json, os, re, subprocess, time
from pathlib import Path

APP = Path("/home/odr/opendab-control-center")
GAIN_FILE = APP / "config/audio-gain.json"
AUDIOENC_CONF = Path("/etc/supervisor/conf.d/odcc-audioenc.conf")
LOG = APP / "logs/audio-gain-manager.log"

PROGRAM = re.compile(r'^\[program:(odcc-audioenc-radio(\d+))\]\s*$')
GAIN_LONG = re.compile(r'(?<!\S)--audio-gain(?:=|\s+)-?\d+(?:\.\d+)?')
GAIN_SHORT = re.compile(r'(?<!\S)-g(?:=|\s+)-?\d+(?:\.\d+)?')

def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def run(args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

def load_gains():
    try:
        raw = GAIN_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    raw = raw.replace("\\n", "\n").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except Exception as e:
        log(f"GAIN FILE ERROR: {e}")
        return {}
    return {str(k): max(-20.0, min(6.0, round(float(v), 1))) for k, v in data.items()}

def save_clean_gains(gains):
    GAIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = GAIN_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(gains, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o664)
    os.replace(tmp, GAIN_FILE)

def strip_gain(cmd):
    cmd = GAIN_LONG.sub("", cmd)
    cmd = GAIN_SHORT.sub("", cmd)
    return re.sub(r'\s{2,}', ' ', cmd).strip()

def patch_audioenc_conf(gains):
    if not AUDIOENC_CONF.exists():
        raise RuntimeError(f"{AUDIOENC_CONF} niet gevonden")
    original = AUDIOENC_CONF.read_text(encoding="utf-8", errors="ignore")
    out, changed = [], []
    current_name = current_index = None

    for line in original.splitlines():
        m = PROGRAM.match(line)
        if m:
            current_name, current_index = m.group(1), m.group(2)
            out.append(line)
            continue
        if line.startswith("[") and not PROGRAM.match(line):
            current_name = current_index = None
        if current_name and line.startswith("command="):
            old_line = line
            cmd = strip_gain(line[len("command="):])
            gain = gains.get(current_index, 0.0)
            line = "command=" + cmd + f" --audio-gain {gain:.1f}"
            if line != old_line:
                changed.append(current_name)
        out.append(line)

    new = "\n".join(out) + ("\n" if original.endswith("\n") else "")
    if new != original:
        tmp = AUDIOENC_CONF.with_suffix(".conf.gain.tmp")
        tmp.write_text(new, encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, AUDIOENC_CONF)
    return sorted(set(changed))

def supervisor_apply(programs):
    if not programs:
        return
    log("supervisor reread: " + run(["/usr/bin/supervisorctl","reread"]).stdout.strip())
    log("supervisor update: " + run(["/usr/bin/supervisorctl","update"]).stdout.strip())
    for program in programs:
        log(program + ": " + run(["/usr/bin/supervisorctl","restart",program]).stdout.strip())

def apply_once():
    gains = load_gains()
    save_clean_gains(gains)
    changed = patch_audioenc_conf(gains)
    supervisor_apply(changed)
    for idx, value in sorted(gains.items(), key=lambda x: int(x[0])):
        log(f"GAIN radio{idx} = {value:+.1f} dB")
    log("GAIN APPLY OK")
    return changed

def signature(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except Exception:
        return None

def watch():
    log("ODCC v0.35c Audio Gain Manager gestart")
    last_gain = last_conf = None
    while True:
        sg, sc = signature(GAIN_FILE), signature(AUDIOENC_CONF)
        if sg != last_gain or sc != last_conf:
            try:
                apply_once()
            except Exception as e:
                log(f"GAIN APPLY ERROR: {e!r}")
            last_gain, last_conf = signature(GAIN_FILE), signature(AUDIOENC_CONF)
        time.sleep(2)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    apply_once() if args.once else watch()

if __name__ == "__main__":
    main()
