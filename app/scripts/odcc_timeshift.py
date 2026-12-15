#!/usr/bin/env python3
"""Timeshift for one station: odcc_timeshift.py <number>

Run by supervisor as odcc-timeshift-radio<number> (core/audioenc_config.py writes the program
when the station's timeshift is on). It records the station's source to its buffer folder and
serves the station's encoder on http://127.0.0.1:<19000+number>/: live until the recording
covers the delay, then the recording from <delay> ago. See core/timeshift.py.

Changes to the delay or the switching take effect while it runs. A change of the source, the
stream key or the buffer folder makes it exit, and supervisor starts it again.
"""
import http.server
import json
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, "/home/odr/opendab-control-center")
from core import bbc_metadata  # noqa: E402
from core import timeshift as ts  # noqa: E402
from core.audioenc_config import harvest_url, harvested_key, stream_key_url  # noqa: E402
from core.project import all_services, read_project, service_number  # noqa: E402

APP = Path("/home/odr/opendab-control-center")
PROJECT = APP / "config/project.json"
STEP = 0.05


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def load(number):
    """(service, harvest URL) for this station, or (None, None)."""
    project = read_project(PROJECT)
    for _, _, s in all_services(project):
        if service_number(s) == number:
            return s, harvest_url(project)
    return None, None


def bbc_id(service):
    """The BBC station to take titles from (BBC metadata workaround on), or None."""
    return bbc_metadata.service_id(service) if bbc_metadata.enabled(service) else None


def bbc_titles(store, holder, stop):
    """BBC metadata workaround: the BBC's now-playing titles into the recording. The BBC reports
    a song as it goes on air, before the stream's audio of it reaches the recorder, so the title
    is stamped bbc_metadata.DELAY_SECONDS into the audio still to come."""
    while not stop.wait(bbc_metadata.POLL_SECONDS):
        sid = holder["bbc"]
        if not sid:
            continue
        r = bbc_metadata.fetch_now(sid)
        if r.get("ok"):
            store.add_title(r["display"], ahead=bbc_metadata.DELAY_SECONDS)
        elif "no song" in r.get("reason", ""):
            store.add_title("", ahead=bbc_metadata.DELAY_SECONDS)     # speech: no song title


def fixed(service, harvest):
    """What the process can't change while running."""
    enc = service.get("encoder") or {}
    return (ts.source_url(service), bool(enc.get("stream_key")), harvest,
            ts.settings(service)["buffer_dir"])


def main():
    number = int(sys.argv[1])
    service, harvest = load(number)
    if service is None or not ts.active(service):
        log(f"radio{number}: timeshift is off or the station is gone; waiting")
        while True:              # supervisor removes this program on the next config deploy
            time.sleep(30)
            service, harvest = load(number)
            if service is not None and ts.active(service):
                break
    base = fixed(service, harvest)
    cfg = {"value": ts.settings(service), "bbc": bbc_id(service)}
    source, stream_key, harvest, _ = base

    def url():
        return stream_key_url(source, harvested_key(harvest)) if stream_key else source

    store = ts.Store(ts.station_dir(service, number))
    resume = False
    try:
        state = json.loads((store.dir / "state.json").read_text())
        resume = state.get("mode") in ("timeshift", "fill") and time.time() - float(state.get("updated", 0)) < 60
    except (OSError, ValueError):
        pass
    player = ts.Player(store, lambda: cfg["value"], resume=resume, log=log)
    recorder = ts.Recorder(store, url, log=log)
    log(f"radio{number}: recording {source} to {store.dir}; delay {cfg['value']['delay_minutes']} min, "
        f"switch {cfg['value']['switch']}" + ("; resuming the timeshift" if resume else ""))

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def do_GET(self):
            if self.path.startswith("/status"):
                body = json.dumps(player.status(recorder)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/aac" if store.kind == "aac" else "audio/mpeg")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            q = queue.Queue(maxsize=600)
            player.subscribe(q)
            log(f"radio{number}: client {self.client_address[0]} connected")
            try:
                while True:
                    self.wfile.write(q.get(timeout=30))
            except Exception:
                pass
            finally:
                player.unsubscribe(q)
                log(f"radio{number}: client disconnected")

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", ts.port(number)), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True, name="http").start()
    recorder.start()
    threading.Thread(target=bbc_titles, args=(store, cfg, recorder.stop), daemon=True, name="bbc").start()

    next_status = next_reload = next_prune = next_now = 0.0
    last_now = None
    mtime = None
    try:
        while True:
            player.step()
            mono = time.monotonic()
            if mono >= next_reload:
                next_reload = mono + 2
                try:
                    m = PROJECT.stat().st_mtime_ns
                except OSError:
                    m = mtime
                if m != mtime:
                    mtime = m
                    s, h = load(number)
                    if s is None or not ts.active(s) or fixed(s, h) != base:
                        log(f"radio{number}: source, stream key, folder or on/off changed; restarting")
                        break
                    if bbc_id(s) != cfg["bbc"]:
                        cfg["bbc"] = bbc_id(s)
                        log(f"radio{number}: BBC metadata workaround {cfg['bbc'] or 'off'}")
                    if ts.settings(s) != cfg["value"]:
                        cfg["value"] = ts.settings(s)
                        log(f"radio{number}: delay {cfg['value']['delay_minutes']} min, switch {cfg['value']['switch']}")
            if mono >= next_status:
                next_status = mono + 5
                try:
                    ts._atomic_json(store.dir / "status.json", player.status(recorder))
                    ts._atomic_json(store.dir / "state.json", {"mode": player.mode, "updated": time.time()})
                except OSError as e:
                    log(f"radio{number}: cannot write status: {e}")
            now_playing = player.now_playing()
            if (now_playing["mode"], now_playing["title"]) != last_now or mono >= next_now:
                last_now, next_now = (now_playing["mode"], now_playing["title"]), mono + 3
                try:
                    ts._atomic_json(store.dir / "now.json", now_playing)
                except OSError:
                    pass
            if mono >= next_prune:
                next_prune = mono + 60
                store.prune(ts.retention_start(player, time.time()))
            time.sleep(STEP)
    finally:
        recorder.stop.set()
        store.close()
        server.shutdown()


if __name__ == "__main__":
    main()
