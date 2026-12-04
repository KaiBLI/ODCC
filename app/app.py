import json
import subprocess
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.system import system_info
from core.supervisor import supervisor_status, supervisor_action
from core.project import load_project, save_project, save_text
from core.dabmux import generate_dabmux
from core.audio_stats import read_audio_levels
from core.audioenc_config import (
    action_all, deploy_audioenc_supervisor, deploy_summary, encoder_states, supervisor_status_text,
)
from core.dabmux_validator import analyze_dabmux_conf
from core.dabmux_parser import parse_dabmux_conf
from core.pad_dashboard import list_pad_services, set_manual_metadata, set_auto_mode, restart_pad, save_logo
from core.capacity import get_capacity_summary
from core.protection import (
    DAB, DABPLUS, EEP_A, UEP, normalize_broadcast_mode, normalize_profile,
    protection_label, service_profile,
)
from core.codec_rules import (
    DEFAULT_SAMPLE_RATE, SAMPLE_RATES, all_bitrate_options, all_sample_rate_options,
    InvalidServicesError, dabmode_args, default_stereo_mode, form_rules, invalid_services,
    service_channels, service_config_error,
    service_sample_rate, service_stereo_mode,
)
from urllib.parse import quote

BASE = Path("/home/odr/opendab-control-center")
PROJECT = BASE / "config" / "project.json"
DABMUX_CONF = Path("/home/odr/config/dabmux.conf")

app = FastAPI(title="OpenDAB Control Center")
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))
templates.env.globals["protection_label"] = protection_label
templates.env.globals["service_profile"] = service_profile
templates.env.globals["broadcast_mode"] = normalize_broadcast_mode
templates.env.globals["service_sample_rate"] = service_sample_rate
templates.env.globals["service_channels"] = service_channels
templates.env.globals["service_stereo_mode"] = service_stereo_mode
templates.env.globals["all_bitrate_options"] = all_bitrate_options
templates.env.globals["all_sample_rate_options"] = all_sample_rate_options
templates.env.globals["form_rules"] = form_rules()


def _form_mode(value, fallback=DABPLUS):
    mode = str(value or fallback).strip().lower()
    return mode if mode in (DAB, DABPLUS) else DABPLUS


def _redirect_with_error(url, error):
    return RedirectResponse(f"{url}?error={quote(error)}", status_code=303)


def _redirect_with_notice(url, notice):
    return RedirectResponse(f"{url}?notice={quote(notice)}", status_code=303)


def _short(text, limit=400):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    status = supervisor_status()
    return templates.TemplateResponse(request, "dashboard.html", {
        "project": project,
        "mux": mux,
        "status": status,
        "page": "dashboard",
    })


@app.get("/multiplex", response_class=HTMLResponse)
def multiplex_page(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    return templates.TemplateResponse(request, "multiplex.html", {
        "project": project,
        "mux": mux,
        "page": "multiplex",
    })


@app.post("/multiplex/save")
async def multiplex_save(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]

    mux["label"] = form.get("label", mux.get("label", "MUX"))
    mux["shortlabel"] = form.get("shortlabel", mux.get("shortlabel", "MUX"))[:8].upper()
    mux["ensemble_id"] = form.get("ensemble_id", mux.get("ensemble_id", "0x8040"))

    country_pack = form.get("country_pack", "")
    if country_pack:
        parts = country_pack.split("|")
        if len(parts) >= 4:
            mux["country"] = parts[0]
            mux["itu_code"] = parts[1]
            mux["ecc"] = parts[2]
            mux["country_id"] = parts[3]
    else:
        mux["ecc"] = form.get("ecc", mux.get("ecc", "0xE3"))

    channel_pack = form.get("channel_pack", "")
    if channel_pack:
        parts = channel_pack.split("|")
        if len(parts) >= 2:
            mux["channel"] = parts[0]
            mux["frequency_mhz"] = parts[1]
    else:
        mux["channel"] = form.get("channel", mux.get("channel", "7B"))
        mux["frequency_mhz"] = form.get("frequency_mhz", mux.get("frequency_mhz", "190.640"))

    mux["transmission_mode"] = int(form.get("transmission_mode", mux.get("transmission_mode", 1)))
    mux["international_table"] = int(form.get("international_table", mux.get("international_table", 1)))
    mux["local_time_offset"] = form.get("local_time_offset", mux.get("local_time_offset", "auto"))

    save_project(PROJECT, project)
    return RedirectResponse("/multiplex", status_code=303)




@app.get("/services", response_class=HTMLResponse)
def services_page(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    return templates.TemplateResponse(request, "services.html", {
        "project": project,
        "mux": mux,
        "page": "services",
    })



@app.get("/config", response_class=HTMLResponse)
def config_page(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    conf = generate_dabmux(mux)
    return templates.TemplateResponse(request, "config.html", {
        "project": project,
        "mux": mux,
        "conf": conf,
        "page": "config",
    })



@app.get("/services/edit/{index}", response_class=HTMLResponse)
def service_edit_page(index: int, request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    if index < 0 or index >= len(mux["services"]):
        return RedirectResponse("/services", status_code=303)
    return templates.TemplateResponse(request, "service_edit.html", {
        "project": project,
        "mux": mux,
        "service": mux["services"][index],
        "index": index,
        "page": "services",
    })


@app.post("/services/save/{index}")
async def service_save(index: int, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]

    if index < 0 or index >= len(mux["services"]):
        return RedirectResponse("/services", status_code=303)

    s = mux["services"][index]
    s["name"] = form.get("name", s["name"])
    s["shortlabel"] = form.get("shortlabel", s["shortlabel"])[:8].upper()
    s["service_id"] = form.get("service_id", s["service_id"])
    s["bitrate"] = int(form.get("bitrate", s["bitrate"]))
    s["protection"] = int(form.get("protection", s["protection"]))
    s["pty"] = int(form.get("pty", s["pty"]))
    s["language"] = int(form.get("language", s["language"]))
    s["zmq_port"] = int(form.get("zmq_port", s["zmq_port"]))
    previous_mode = normalize_broadcast_mode(s)
    s["broadcast_mode"] = _form_mode(form.get("broadcast_mode"), normalize_broadcast_mode(s))
    s["protection_profile"] = normalize_profile(
        form.get("protection_profile", s.get("protection_profile")), s["broadcast_mode"])

    enc = s.get("encoder") or {}
    if s["broadcast_mode"] == DAB:
        enc["codec"] = "mp2"
    elif enc.get("codec") in ("mp2", "mpeg", "mpeg2", "dab", "mpeg-layer-2"):
        enc["codec"] = "aacplus"
    if enc:
        enc["bitrate"] = s["bitrate"]
        # This form has no sample-rate field. If a mode change leaves the encoder's
        # rate invalid (32 kHz for MP2, 24 kHz for DAB+), use 48 kHz, which both accept.
        if service_sample_rate(s) not in SAMPLE_RATES[s["broadcast_mode"]]:
            enc["sample_rate"] = DEFAULT_SAMPLE_RATE
        # A DAB+ channel mode carries no MP2 choice (and the reverse), so a mode change
        # resets it to the encoder's default: joint stereo for 2-channel MP2.
        if s["broadcast_mode"] != previous_mode:
            enc["stereo_mode"] = default_stereo_mode(s["broadcast_mode"], service_channels(s))
    s["encoder"] = enc

    # Nothing is saved unless the service validates, so the changes above are discarded on error.
    error = service_config_error(s)
    if error:
        return _redirect_with_error(f"/services/edit/{index}", error)

    save_project(PROJECT, project)
    return RedirectResponse("/services", status_code=303)



def _next_service_id(services):
    used = []
    for item in services:
        try:
            used.append(int(str(item.get("service_id", "0")).lower().replace("0x", ""), 16))
        except Exception:
            pass
    n = 0x1001
    while n in used:
        n += 1
    return hex(n)


def _next_zmq_port(services):
    used = set()
    for item in services:
        try:
            used.add(int(item.get("zmq_port", 9000)))
        except Exception:
            pass
    port = 9001
    while port in used:
        port += 1
    return port


@app.get("/services/new", response_class=HTMLResponse)
def service_new_page(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    return templates.TemplateResponse(request, "service_new.html", {
        "project": project,
        "mux": mux,
        "next_service_id": _next_service_id(mux["services"]),
        "next_zmq_port": _next_zmq_port(mux["services"]),
        "page": "services",
    })


@app.post("/services/new/save")
async def service_new_save(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]

    broadcast_mode = _form_mode(form.get("broadcast_mode"))
    protection_profile = normalize_profile(form.get("protection_profile"), broadcast_mode)

    error = service_config_error({
        "broadcast_mode": broadcast_mode,
        "protection_profile": protection_profile,
        "protection": form.get("protection", 3),
        "bitrate": form.get("bitrate", 96),
        "encoder": {"sample_rate": DEFAULT_SAMPLE_RATE},
    })
    if error:
        return _redirect_with_error("/services/new", error)

    mux["services"].append({
        "name": form.get("name", "New Service"),
        "shortlabel": form.get("shortlabel", "NEWSRV")[:8].upper(),
        "service_id": form.get("service_id", _next_service_id(mux["services"])),
        "bitrate": int(form.get("bitrate", 96)),
        "protection": int(form.get("protection", 3)),
        "pty": int(form.get("pty", 10)),
        "language": int(form.get("language", 9)),
        "zmq_port": int(form.get("zmq_port", _next_zmq_port(mux["services"]))),
        "broadcast_mode": broadcast_mode,
        "protection_profile": protection_profile,
        "encoder": {
            "source_url": "",
            "input_type": "tcp",
            "codec": "mp2" if broadcast_mode == "dab" else "aacplus",
            "bitrate": int(form.get("bitrate", 96)),
            "channels": 2,
            "stereo_mode": default_stereo_mode(broadcast_mode, 2),
            "sample_rate": 48000,
            "output_url": f"tcp://127.0.0.1:{form.get('zmq_port', _next_zmq_port(mux['services']))}",
            "autostart": False,
            "restart_on_fault": True,
            "limiter_enabled": False,
        },
    })

    save_project(PROJECT, project)
    return RedirectResponse("/services", status_code=303)


@app.post("/services/delete/{index}")
def service_delete(index: int):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    if 0 <= index < len(mux["services"]):
        mux["services"].pop(index)
        save_project(PROJECT, project)
    return RedirectResponse("/services", status_code=303)



@app.get("/encoders", response_class=HTMLResponse)
def encoders_page(request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    status_text = supervisor_status_text()
    return templates.TemplateResponse(request, "encoders.html", {
        "project": project,
        "mux": mux,
        "invalid_services": invalid_services(project),
        "encoder_states": encoder_states(project, status_text),
        "supervisor": status_text,
        "page": "encoders",
    })



def _default_encoder(service):
    return {
        "source_url": service.get("source_url", ""),
        "input_type": service.get("input_type", "stream"),
        "codec": service.get("codec", "aacplus"),
        "bitrate": int(service.get("bitrate", 96)),
        "channels": int(service.get("channels", 2)),
        "stereo_mode": service_stereo_mode(service),
        "sample_rate": int(service.get("sample_rate", 48000)),
        "output_url": service.get("output_url", f"tcp://127.0.0.1:{service.get('zmq_port', 9001)}"),
        "autostart": service.get("autostart", True),
        "restart_on_fault": service.get("restart_on_fault", True),
        "limiter_enabled": bool((service.get("encoder") or {}).get("limiter_enabled", False)),
    }


def _encoder_codec_args(codec):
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


def _encoder_command(enc):
    import shlex

    source = str(enc.get("source_url", "")).strip()
    input_type = str(enc.get("input_type") or "").strip().lower()
    low = source.lower()

    if low.startswith(("http://", "https://", "rtsp://", "mms://")):
        input_type = "stream"
    elif low.endswith(".wav") or input_type in ("file", "wav"):
        input_type = "wav"
    elif low.endswith(".raw") or input_type == "raw":
        input_type = "raw"
    else:
        input_type = "stream"

    cmd = ["/usr/bin/odr-audioenc"]

    if input_type == "wav":
        cmd += ["-i", source, "-f", "wav"]
    elif input_type == "raw":
        cmd += ["-i", source, "-f", "raw"]
    else:
        cmd += ["-v", source, "-C", str(enc.get("vlc_cache", 3000))]

    cmd += _encoder_codec_args(enc.get("codec"))
    cmd += dabmode_args(enc.get("codec"), enc.get("channels", 2), enc.get("stereo_mode"))
    cmd += ["-b", str(enc.get("bitrate", 96))]
    cmd += ["-c", str(enc.get("channels", 2))]
    cmd += ["-r", str(enc.get("sample_rate", 48000))]
    cmd += ["-o", str(enc.get("output_url", ""))]

    return shlex.join(cmd)


@app.get("/encoders/edit/{index}", response_class=HTMLResponse)
def encoder_edit_page(index: int, request: Request):
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    if index < 0 or index >= len(mux["services"]):
        return RedirectResponse("/encoders", status_code=303)

    service = mux["services"][index]
    enc = service.get("encoder", _default_encoder(service))
    command = _encoder_command(enc)

    return templates.TemplateResponse(request, "encoder_edit.html", {
        "project": project,
        "mux": mux,
        "service": service,
        "enc": enc,
        "command": command,
        "index": index,
        "page": "encoders",
    })


@app.post("/encoders/save/{index}")
async def encoder_save(index: int, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]

    if index < 0 or index >= len(mux["services"]):
        return RedirectResponse("/encoders", status_code=303)

    service = mux["services"][index]
    # Record the current profile explicitly so a codec change can't swap it via the mode default.
    previous_profile = service_profile(service)
    enc = {
        "source_url": form.get("source_url", ""),
        "input_type": form.get("input_type", "stream"),
        "codec": form.get("codec", "aacplus"),
        "bitrate": int(form.get("bitrate", service.get("bitrate", 96))),
        "channels": int(form.get("channels", 2)),
        "stereo_mode": form.get("stereo_mode", "stereo"),
        "sample_rate": int(form.get("sample_rate", 48000)),
        "output_url": form.get("output_url", f"tcp://127.0.0.1:{service.get('zmq_port', 9001)}"),
        "autostart": form.get("autostart", "true") == "true",
        "restart_on_fault": form.get("restart_on_fault", "true") == "true",
        "limiter_enabled": bool((service.get("encoder") or {}).get("limiter_enabled", False)),
    }

    service["encoder"] = enc
    service["bitrate"] = enc["bitrate"]
    service["channels"] = enc["channels"]
    service["output_url"] = enc["output_url"]

    codec = str(enc.get("codec", "aacplus")).strip().lower().replace("_", "-")
    service["broadcast_mode"] = DAB if codec in ("mp2", "mpeg", "dab", "mpeg-layer-2", "mpeg2") else DABPLUS
    if service["broadcast_mode"] == DABPLUS:
        enc["stereo_mode"] = default_stereo_mode(DABPLUS, enc["channels"])

    service["protection_profile"] = previous_profile
    if service["broadcast_mode"] == DABPLUS and previous_profile == UEP:
        # DAB+ can't use UEP: move to the nearest EEP-A level (UEP 5 has no EEP equivalent, so it becomes 4).
        service["protection_profile"] = EEP_A
        service["protection"] = min(int(service.get("protection", 3)), 4)

    error = service_config_error(service)
    if error:
        return _redirect_with_error(f"/encoders/edit/{index}", error)

    save_project(PROJECT, project)
    return RedirectResponse("/encoders", status_code=303)


@app.get("/config-files", response_class=HTMLResponse)
def config_files_page(request: Request):
    path = Path("/home/odr/config/dabmux.conf")
    conf = path.read_text(errors="ignore") if path.exists() else "dabmux.conf not found"
    size = path.stat().st_size if path.exists() else 0
    return templates.TemplateResponse(request, "config_files.html", {
        "conf": conf,
        "size": size,
        "page": "configfiles",
    })


@app.post("/config-files/import")
def config_files_import():
    source = Path("/home/odr/config/dabmux.conf")
    project_file = PROJECT
    if not source.exists():
        return RedirectResponse("/config-files", status_code=303)

    parsed = parse_dabmux_conf(source)
    project = load_project(project_file)
    mux = project["multiplexes"][0]

    for key in ["label", "shortlabel", "ensemble_id", "ecc", "international_table",
                "local_time_offset", "sfn", "tist_offset", "services"]:
        mux[key] = parsed[key]

    for service in mux.get("services", []):
        broadcast_mode = _form_mode(service.get("broadcast_mode"))
        service["broadcast_mode"] = broadcast_mode
        service["protection_profile"] = normalize_profile(service.get("protection_profile"), broadcast_mode)

        enc = service.get("encoder") or {}
        enc.setdefault("source_url", "")
        enc.setdefault("input_type", "tcp")
        enc["codec"] = "mp2" if broadcast_mode == "dab" else "aacplus"
        enc.setdefault("channels", 2)
        enc.setdefault("stereo_mode", default_stereo_mode(broadcast_mode, enc["channels"]))
        enc.setdefault("sample_rate", 48000)
        enc.setdefault("output_url", f"tcp://127.0.0.1:{service.get('zmq_port', 9001)}")
        enc.setdefault("autostart", False)
        enc.setdefault("restart_on_fault", True)
        enc.setdefault("limiter_enabled", False)
        enc["bitrate"] = int(service.get("bitrate", 96))
        service["encoder"] = enc

    if mux.get("ecc", "").lower() == "0xe3":
        mux["country"] = "Netherlands"
        mux["itu_code"] = "HOL"
        mux["country_id"] = "0x8"

    save_project(project_file, project)
    return RedirectResponse("/multiplex", status_code=303)


@app.get("/validator", response_class=HTMLResponse)
def validator_page(request: Request):
    result = analyze_dabmux_conf(Path("/home/odr/config/dabmux.conf"))
    return templates.TemplateResponse(request, "validator.html", {
        "result": result,
        "page": "validator",
    })


@app.post("/encoders/deploy")
def encoders_deploy():
    project = load_project(PROJECT)
    try:
        deploy_audioenc_supervisor(project)
    except InvalidServicesError as exc:
        return _redirect_with_error(
            "/encoders", f"Deploy refused: {len(exc.errors)} invalid service(s). The running config was kept.")
    except subprocess.CalledProcessError as exc:
        step = " ".join(exc.cmd[2:4]) if len(exc.cmd) > 3 else " ".join(exc.cmd)
        return _redirect_with_error(
            "/encoders", _short(f"Deploy failed at '{step}' (exit {exc.returncode}): {exc.output or ''}"))
    return _redirect_with_notice("/encoders", deploy_summary(project, supervisor_status_text()))


def _action_result(label, output):
    """Show what supervisorctl said; any ERROR line makes it an error banner."""
    text = _short(f"{label}: {output}")
    if "ERROR" in str(output):
        return _redirect_with_error("/encoders", text)
    return _redirect_with_notice("/encoders", text)


@app.post("/encoders/start-all")
def encoders_start_all():
    return _action_result("Start All", action_all("start"))


@app.post("/encoders/stop-all")
def encoders_stop_all():
    return _action_result("Stop All", action_all("stop"))


@app.post("/encoders/restart-all")
def encoders_restart_all():
    return _action_result("Restart All", action_all("restart"))


@app.get("/api/audio-levels")
def api_audio_levels():
    return read_audio_levels()


@app.get("/pad", response_class=HTMLResponse)
def pad_sls_page(request: Request):
    return templates.TemplateResponse(request, "pad_sls.html", {
        "page": "pad",
    })


@app.get("/api/pad/services")
def api_pad_services():
    return list_pad_services()


@app.post("/api/pad/metadata/{index}")
async def api_pad_metadata(index: int, request: Request):
    data = await request.json()
    return set_manual_metadata(index, data.get("artist", ""), data.get("title", ""))




@app.post("/api/pad/auto/{index}")
def api_pad_auto(index: int):
    return set_auto_mode(index)

@app.post("/api/pad/restart/{index}")
def api_pad_restart(index: int):
    return restart_pad(index)


@app.post("/api/pad/logo/{index}")
async def api_pad_logo(index: int, request: Request):
    data = await request.json()
    return save_logo(index, data.get("data", ""))


@app.get("/api/capacity")
def api_capacity():
    return get_capacity_summary()

@app.get("/api/system")
def api_system():
    return system_info()


@app.get("/api/status")
def api_status():
    project = load_project(PROJECT)
    mux = project["multiplexes"][0]
    return {
        "system": system_info(),
        "mux": {
            "label": mux["label"],
            "shortlabel": mux["shortlabel"],
            "channel": mux["channel"],
            "services": len(mux["services"]),
            "capacity_used": get_capacity_summary()["used"],
            "capacity_total": get_capacity_summary()["total"],
            "capacity_free": get_capacity_summary()["free"],
        },
        "supervisor": supervisor_status(),
    }


@app.post("/generate")
def generate():
    import subprocess
    tool="/home/odr/opendab-control-center/scripts/odcc_mux_sync_once.py"
    r=subprocess.run(["/home/odr/opendab-control-center/venv/bin/python", tool], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise RuntimeError("Mux sync failed: " + r.stdout)
    return RedirectResponse("/", status_code=303)

@app.get("/preview/dabmux.conf", response_class=PlainTextResponse)
def preview_dabmux():
    project = load_project(PROJECT)
    return generate_dabmux(project["multiplexes"][0])


@app.post("/start/{name}")
def start(name: str):
    supervisor_action("start", name)
    return RedirectResponse("/", status_code=303)


@app.post("/stop/{name}")
def stop(name: str):
    supervisor_action("stop", name)
    return RedirectResponse("/", status_code=303)


@app.post("/restart/{name}")
def restart(name: str):
    supervisor_action("restart", name)
    return RedirectResponse("/", status_code=303)


# === ODCC v0.35 AUDIO GAIN API ===
from fastapi import Body
from fastapi.responses import JSONResponse as _ODCCGainJSONResponse
import json as _odcc_gain_json
import os as _odcc_gain_os
from pathlib import Path as _ODCCGainPath

_ODCC_GAIN_FILE = _ODCCGainPath("/home/odr/opendab-control-center/config/audio-gain.json")

def _odcc_load_gains():
    try:
        raw = _ODCC_GAIN_FILE.read_text(encoding="utf-8").replace("\\n", "\n").strip()
        if not raw:
            return {}
        d = _odcc_gain_json.loads(raw)
        return {str(k): float(v) for k, v in d.items()}
    except Exception:
        return {}

def _odcc_save_gains(d):
    _ODCC_GAIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _ODCC_GAIN_FILE.with_suffix(".json.tmp")
    tmp.write_text(_odcc_gain_json.dumps(d, indent=2) + "\n", encoding="utf-8")
    _odcc_gain_os.chmod(tmp, 0o664)
    _odcc_gain_os.replace(tmp, _ODCC_GAIN_FILE)

@app.get("/api/audioenc/gains")
def odcc_audioenc_gains():
    return _ODCCGainJSONResponse(_odcc_load_gains())

@app.post("/api/audioenc/gain/{service_index}")
def odcc_audioenc_gain(service_index: int, payload: dict = Body(...)):
    if service_index < 1 or service_index > 64:
        return _ODCCGainJSONResponse({"ok": False, "error": "invalid service index"}, status_code=400)
    try:
        gain = round(float(payload.get("gain", 0.0)), 1)
    except Exception:
        return _ODCCGainJSONResponse({"ok": False, "error": "invalid gain"}, status_code=400)
    gain = max(-20.0, min(6.0, gain))
    gains = _odcc_load_gains()
    gains[str(service_index)] = gain
    _odcc_save_gains(gains)
    return _ODCCGainJSONResponse({"ok": True, "service_index": service_index, "gain": gain})
# === END ODCC v0.35 AUDIO GAIN API ===

# === ODCC v0.42c PER-SERVICE AUDIO LIMITER API ===
@app.get("/api/audioenc/limiters")
def odcc_audioenc_limiters():
    project = load_project(PROJECT)
    services = project["multiplexes"][0].get("services", [])
    return _ODCCGainJSONResponse({str(i): bool((s.get("encoder") or {}).get("limiter_enabled", False)) for i, s in enumerate(services, 1)})

@app.post("/api/audioenc/limiter/{service_index}")
def odcc_audioenc_limiter(service_index: int, payload: dict = Body(...)):
    project = load_project(PROJECT)
    services = project["multiplexes"][0].get("services", [])
    if service_index < 1 or service_index > len(services):
        return _ODCCGainJSONResponse({"ok": False, "error": "invalid service index"}, status_code=400)
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        return _ODCCGainJSONResponse({"ok": False, "error": "enabled must be true or false"}, status_code=400)
    service = services[service_index - 1]
    previous = dict(service.get("encoder") or {})
    enc = dict(previous or _default_encoder(service))
    enc["limiter_enabled"] = enabled
    service["encoder"] = enc
    try:
        save_project(PROJECT, project)
        deploy_audioenc_supervisor(project)
    except Exception as exc:
        service["encoder"] = previous
        save_project(PROJECT, project)
        try: deploy_audioenc_supervisor(project)
        except Exception: pass
        status = 409 if isinstance(exc, InvalidServicesError) else 500
        return _ODCCGainJSONResponse({"ok": False, "error": "limiter deploy failed: " + str(exc)}, status_code=status)
    return _ODCCGainJSONResponse({"ok": True, "service_index": service_index, "enabled": enabled, "ceiling_dbfs": -1.0})
# === END ODCC v0.42c PER-SERVICE AUDIO LIMITER API ===

# === ODCC v0.37a PAD MANUAL METADATA API ===
@app.post('/api/pad/mode/{index}')
async def api_pad_mode(index: int, request: Request):
    data=await request.json()
    mode=str(data.get('mode','AUTO')).upper().strip()
    if mode=='MANUAL':
        d=Path(f'/home/odr/pad/radio{index}')
        d.mkdir(parents=True,exist_ok=True)
        (d/'metadata_mode.txt').write_text('MANUAL\n')
        return {'ok':True,'mode':'MANUAL'}
    return set_auto_mode(index)

@app.post('/api/pad/radiotext/{index}')
async def api_pad_radiotext(index: int, request: Request):
    import json
    data=await request.json()
    text=str(data.get('text','')).strip()
    d=Path(f'/home/odr/pad/radio{index}')
    d.mkdir(parents=True,exist_ok=True)
    (d/'metadata_mode.txt').write_text('MANUAL\n')
    (d/'metadata.json').write_text(json.dumps({'artist':'','title':'','radiotext':text},indent=2))
    (d/'dls.txt').write_text((text or ' ')+'\n')
    restart_pad(index)
    return {'ok':True,'mode':'MANUAL','radiotext':text}
# === END ODCC v0.37a PAD MANUAL METADATA API ===



@app.get("/about")
def about_page(request: Request):
    return templates.TemplateResponse(request, "about.html", {"request": request})
