import asyncio
import hashlib
import ipaddress
import json
import re
import subprocess
import time
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.system import system_info
from core.supervisor import supervisor_status, supervisor_action
from core.project import (
    all_services, load_project, migrate_project, new_service_number, number_at, save_project, save_text,
    service_number,
)
from core.dls_rotation import DLS_MAX, normalize_central, normalize_station, station_settings
from core.dabmux import generate_dabmux
from core.audio_stats import read_audio_levels
from core.audioenc_config import (
    DEFAULT_HARVEST_URL, StreamKeyError, action_all, deploy_audioenc_supervisor, deploy_summary,
    encoder_states, fetch_skey, harvest_url, input_port, is_external, supervisor_status_text,
)
from core.dabmux_validator import analyze_dabmux_conf
from core.dabmux_parser import parse_dabmux_conf
from core import branding
from core import theme
from core import listen
from core import album_art
from core import station_art
from core import timeshift
from core import bbc_metadata
from core import now_playing as now_playing_module
from core.now_playing import now_playing
from core.pad_dashboard import list_pad_services, set_manual_metadata, set_auto_mode, restart_pad, save_logo
from core.capacity import get_capacity_summary
from core.service_list import service_rows
from core.visuals import visuals as ensemble_visuals
from core import transmitters as txm
from starlette.concurrency import run_in_threadpool
from core.languages import LANGUAGES
from core.components import (
    LABEL_MAX, find_primary, insert_position, is_secondary, primaries, secondaries_of,
)
from core.schedule import DAY_NAMES, ScheduleError, describe_slot, normalize_schedule
from core.reconfig import (
    MAX_LEAD_CIFS, ReconfigError, can_drop, describe_size, normalize_reconfig, reconfig_enabled,
    reconfig_settings, size_at, size_reason,
)
from core.reconfig import capacity as reconfig_capacity
from core.schedule import status as schedule_status
from core.ensembles import (
    DEFAULT_PORTS, LEGACY_CONF, PORT_FIELDS, conf_path, edi_output_enabled, edi_settings, ensemble_errors,
    mux_index, mux_name, mux_ports, program_name, suggest_input_port, suggest_ports, unique_name,
    zmq_output_enabled,
)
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
branding.BRAND_DIR = BASE / "config" / "branding"
templates.env.globals["brand_logo"] = branding.logo_url
templates.env.globals["brand_custom"] = branding.is_custom
templates.env.globals["theme_css"] = theme.theme_css
templates.env.globals["theme_current"] = theme.current
templates.env.globals["theme_presets"] = theme.presets
templates.env.globals["service_rows"] = service_rows
templates.env.globals["station_art_url"] = lambda s: station_art.url(service_number(s))
CSS_DIR = (BASE / "static" / "css").resolve()


@app.middleware("http")
async def themed_stylesheets(request: Request, call_next):
    """Serve /static/css/*.css recoloured for the theme chosen under Settings (see core/theme.py).

    no-cache with an ETag of the recoloured bytes: a browser keeps its copy, but checks it on each
    load, so a theme change shows on the next page.
    """
    path = request.url.path
    if request.method in ("GET", "HEAD") and path.startswith("/static/css/") and path.endswith(".css"):
        file = (CSS_DIR / path[len("/static/css/"):]).resolve()
        if file.is_relative_to(CSS_DIR) and file.is_file():
            body = theme.stylesheet(file, theme.current())
            etag = '"%s"' % hashlib.sha1(body).hexdigest()[:20]
            headers = {"Cache-Control": "no-cache", "ETag": etag}
            if request.headers.get("if-none-match") == etag:
                return Response(status_code=304, headers=headers)
            return Response(body if request.method == "GET" else b"", media_type="text/css", headers=headers)
    return await call_next(request)
templates.env.globals["protection_label"] = protection_label
templates.env.globals["service_profile"] = service_profile
templates.env.globals["broadcast_mode"] = normalize_broadcast_mode
templates.env.globals["service_sample_rate"] = service_sample_rate
templates.env.globals["service_channels"] = service_channels
templates.env.globals["service_stereo_mode"] = service_stereo_mode
templates.env.globals["all_bitrate_options"] = all_bitrate_options
templates.env.globals["all_sample_rate_options"] = all_sample_rate_options
templates.env.globals["languages"] = LANGUAGES
templates.env.globals["is_secondary"] = is_secondary
templates.env.globals["is_external"] = is_external
templates.env.globals["bauer_harvest_url"] = harvest_url
templates.env.globals["bauer_default_harvest_url"] = DEFAULT_HARVEST_URL
templates.env.globals["find_primary"] = find_primary
templates.env.globals["secondaries_of"] = secondaries_of
templates.env.globals["schedule_status"] = schedule_status
templates.env.globals["describe_slot"] = describe_slot
templates.env.globals["day_names"] = DAY_NAMES
templates.env.globals["label_max"] = LABEL_MAX
templates.env.globals["form_rules"] = form_rules()
templates.env.globals["dabmux_conf"] = lambda mux: str(conf_path(mux))
templates.env.globals["dabmux_program"] = program_name
templates.env.globals["mux_ports"] = mux_ports
templates.env.globals["port_fields"] = PORT_FIELDS
templates.env.globals["zmq_output_enabled"] = zmq_output_enabled
templates.env.globals["edi_output_enabled"] = edi_output_enabled
templates.env.globals["edi_settings"] = edi_settings
templates.env.globals["reconfig_enabled"] = reconfig_enabled
templates.env.globals["can_drop"] = can_drop
templates.env.globals["reconfig_settings"] = reconfig_settings
templates.env.globals["reconfig_capacity"] = reconfig_capacity
templates.env.globals["max_lead_cifs"] = MAX_LEAD_CIFS
templates.env.globals["describe_size"] = describe_size
templates.env.globals["size_at"] = size_at
templates.env.globals["size_reason"] = size_reason

MUX_COOKIE = "odcc_mux"


def _form_mode(value, fallback=DABPLUS):
    mode = str(value or fallback).strip().lower()
    return mode if mode in (DAB, DABPLUS) else DABPLUS


def _select(request, project, form=None):
    """(index, mux) of the ensemble being worked on.

    A form's hidden "mux" field wins, so a form always saves to the ensemble it was opened
    for even if another tab switched ensembles; then ?mux=, then the cookie, then the first.
    """
    for name in ((form or {}).get("mux"), request.query_params.get("mux"), request.cookies.get(MUX_COOKIE)):
        if name:
            k = mux_index(project, name)
            if k is not None:
                return k, project["multiplexes"][k]
    return 0, project["multiplexes"][0]


def _redirect(url, mux=None, **params):
    """303 redirect; with mux, also make that ensemble the selected one."""
    query = "&".join(f"{key}={quote(str(value))}" for key, value in params.items() if value)
    response = RedirectResponse(f"{url}?{query}" if query else url, status_code=303)
    if mux is not None:
        response.set_cookie(MUX_COOKIE, mux_name(mux), max_age=10 * 365 * 24 * 3600, samesite="lax")
    return response


def _redirect_with_error(url, error, mux=None):
    return _redirect(url, mux, error=error)


def _redirect_with_notice(url, notice, mux=None):
    return _redirect(url, mux, notice=notice)


def _host_error(project):
    """First problem that stops the ensembles running side by side (ports, names, IDs), or None."""
    errors = ensemble_errors(project)
    return errors[0] if errors else None


def _mux_conf_file(k, mux):
    """The ensemble's dabmux-<id>.conf; before the first sync the first ensemble's is still dabmux.conf."""
    path = conf_path(mux)
    if not path.exists() and k == 0 and LEGACY_CONF.exists():
        return LEGACY_CONF
    return path


def _short(text, limit=400):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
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
    k, mux = _select(request, project)
    return templates.TemplateResponse(request, "multiplex.html", {
        "project": project,
        "mux": mux,
        "mux_index": k,
        "page": "multiplex",
        "mux_transmitters": txm.of_mux(project, mux),
        "tx_frequency_hz": txm.mux_frequency_hz(mux),
        "tx_warnings": txm.tii_clashes(project, mux),
        "tx_sources": {t["id"]: txm.expected_source(project, t, mux) for t in txm.of_mux(project, mux)},
        "tx_eti_port": _mux_eti_port_or_none(mux),
    })


@app.get("/ensembles/select")
def ensemble_select(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    target = request.query_params.get("next") or "/"
    if not target.startswith("/") or target.startswith("//"):
        target = "/"
    # Edit pages are per ensemble: after switching, go to its list instead.
    for prefix, page in (("/services/", "/services"), ("/encoders/edit/", "/encoders")):
        if target.startswith(prefix):
            target = page
    return _redirect(target, mux)


@app.post("/ensembles/new")
async def ensemble_new(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    _, current = _select(request, project, form)
    label = str(form.get("label") or "New Ensemble").strip()[:16] or "New Ensemble"

    used_eids = {str(m.get("ensemble_id", "")).lower() for m in project["multiplexes"]}
    eid = int(str(current.get("ensemble_id") or "0x8040"), 16) if str(current.get("ensemble_id", "")).lower().startswith("0x") else 0x8040
    while hex(eid) in used_eids:
        eid += 1

    mux = {
        "id": unique_name(project, form.get("config_name") or label),
        "label": label,
        "shortlabel": label[:8],
        "ensemble_id": hex(eid),
        "channel": current.get("channel", "7B"),
        "frequency_mhz": current.get("frequency_mhz", "190.640"),
        "ports": suggest_ports(project),
        "services": [],
    }
    for key in ("ecc", "country", "itu_code", "country_id", "international_table", "local_time_offset",
                "channel", "frequency_mhz", "transmission_mode", "sfn", "tist_offset"):
        if key in current:
            mux[key] = current[key]
    project["multiplexes"].append(mux)

    error = _host_error(project)
    if error:
        return _redirect_with_error("/multiplex", error)
    save_project(PROJECT, project)
    return _redirect_with_notice(
        "/multiplex", f"Ensemble {label} added as {program_name(mux)}. Check its ports and channel.", mux)


@app.post("/ensembles/delete")
async def ensemble_delete(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)
    if len(project["multiplexes"]) < 2:
        return _redirect_with_error("/multiplex", "The last ensemble can't be deleted.", mux)
    if mux.get("services"):
        return _redirect_with_error(
            "/multiplex", f"Delete or move the {len(mux['services'])} service(s) of {mux.get('label')} first.", mux)
    project["multiplexes"].pop(k)
    for tx in txm.of_mux(project, mux):
        tx["mux"] = None
    save_project(PROJECT, project)
    return _redirect_with_notice(
        "/multiplex", f"Ensemble {mux.get('label')} deleted; {program_name(mux)} will be stopped.",
        project["multiplexes"][0])


@app.post("/multiplex/save")
async def multiplex_save(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)
    old_hz = txm.mux_frequency_hz(mux)
    old_eti_port = _mux_eti_port_or_none(mux)

    config_name = str(form.get("config_name", mux_name(mux))).strip().lower()
    for tx in txm.of_mux(project, mux):
        tx["mux"] = config_name       # its transmitters follow a rename
    mux["id"] = config_name
    ports = dict(mux_ports(mux))
    for key in DEFAULT_PORTS:
        value = str(form.get(f"port_{key}", ports[key])).strip()
        ports[key] = int(value) if value.isdigit() else value
    mux["ports"] = ports
    eti = str(form.get("eti_tcp_port", mux.get("eti_tcp_port") or "")).strip()
    if eti:
        mux["eti_tcp_port"] = int(eti) if eti.isdigit() else eti
    else:
        mux.pop("eti_tcp_port", None)
    mux["zmq_metadata"] = form.get("zmq_metadata", "true" if mux.get("zmq_metadata") else "false") == "true"
    if form.get("outputs_form"):  # the checkboxes send nothing when unticked
        mux["zmq_output"] = bool(form.get("zmq_output"))
        mux["edi_output"] = bool(form.get("edi_output"))
        edi = {}
        for key in ("tcp_port", "udp_destination", "udp_port"):
            value = str(form.get(f"edi_{key}", "")).strip()
            if value:
                edi[key] = int(value) if key != "udp_destination" and value.isdigit() else value
        if edi:
            mux["edi"] = edi
        else:
            mux.pop("edi", None)
    if form.get("reconfig_form"):
        lead = str(form.get("reconfig_lead_cifs") or "").strip()
        mux["reconfig"] = {
            "enabled": bool(form.get("reconfig_enabled")),
            "mode": str(form.get("reconfig_mode") or "announce"),
            "lead_cifs": int(lead) if lead.isdigit() else lead,
        }

    mux["label"] = form.get("label", mux.get("label", "MUX"))
    mux["shortlabel"] = form.get("shortlabel", mux.get("shortlabel", "MUX"))[:8]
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

    # Nothing is saved if the ensembles would clash: the form shows the problem instead.
    error = _host_error(project)
    if error:
        return _redirect_with_error("/multiplex", error)
    save_project(PROJECT, project)

    # A new channel or ZMQ output port goes to the ensemble's transmitters at once (they reboot).
    hz = txm.mux_frequency_hz(mux)
    eti_port = _mux_eti_port_or_none(mux)
    txs = txm.of_mux(project, mux)
    if hz is None or (hz == old_hz and eti_port == old_eti_port) or not txs:
        return _redirect("/multiplex", mux)
    results = await run_in_threadpool(txm.write_many, txs, hz, eti_port, txm.server_ip_setting(project))
    done = [t["name"] for t in txs if results[t["id"]] is True]
    failed = [f"{t['name']} ({results[t['id']]})" for t in txs if isinstance(results[t["id"]], str)]
    where = f"{mux.get('channel')} ({hz / 1e6:.3f} MHz)" + (f", ZMQ output port {eti_port}" if eti_port else "")
    if failed:
        return _redirect_with_error("/multiplex", f"Saved, and the ensemble is now on {where}, but it could not be "
                                    f"written to {', '.join(failed)}. Use Save and apply below once they can be "
                                    "reached." + (f" Written to {', '.join(done)}, now restarting." if done else ""), mux)
    if done:
        return _redirect_with_notice("/multiplex", f"Saved. {where}: written to {', '.join(done)}, now "
                                     "restarting (off air for a few seconds).", mux)
    return _redirect("/multiplex", mux)




def _mux_eti_port_or_none(mux):
    try:
        return txm.mux_eti_port(mux)
    except txm.TransmitterError:
        return None


async def _tx_write(project, tx, mux):
    """Write a transmitter's saved settings plus the ensemble's frequency and ETI source (this
    server and the ensemble's ZMQ output port), in a worker thread. True / False as Client.write;
    raises TransmitterError."""
    hz = txm.mux_frequency_hz(mux)
    if hz is None:
        raise txm.TransmitterError(f"{mux.get('label')} has no channel to transmit on")
    port = txm.mux_eti_port(mux)
    server_ip = txm.server_ip_setting(project)

    def work():
        return txm._client(tx).write(tx.get("settings"), hz, txm.source_for(tx, port, server_ip))
    try:
        return await run_in_threadpool(work)
    finally:
        txm.forget_status(tx)


@app.get("/services", response_class=HTMLResponse)
def services_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    return templates.TemplateResponse(request, "services.html", {
        "project": project,
        "mux": mux,
        "page": "services",
    })



@app.get("/config", response_class=HTMLResponse)
def config_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    conf = generate_dabmux(mux)
    return templates.TemplateResponse(request, "config.html", {
        "project": project,
        "mux": mux,
        "conf": conf,
        "capacity": get_capacity_summary(k, project),
        "page": "config",
    })



# --- sidebar logo (Settings), see core/branding.py ----------------------------------------

@app.get("/branding/logo")
def branding_logo():
    path = branding.current()
    if path is None:
        return RedirectResponse(branding.DEFAULT_LOGO, status_code=302)
    ext = path.suffix.lstrip(".")
    # The URL carries the file's mtime, so it can be cached for long.
    return FileResponse(path, media_type=branding.TYPES[ext], headers={
        "Cache-Control": "max-age=86400", "X-Content-Type-Options": "nosniff"})


@app.post("/settings/logo")
async def settings_logo(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    upload = form.get("logo")
    data = await upload.read(branding.MAX_BYTES + 1) if hasattr(upload, "read") else b""
    try:
        branding.save_logo(data)
    except branding.BrandingError as e:
        return _redirect_with_error("/config", f"Logo not changed: {e}.", mux)
    except OSError as e:
        return _redirect_with_error("/config", f"Logo not changed: cannot store it ({e}).", mux)
    return _redirect_with_notice("/config", "Logo changed.", mux)


@app.post("/settings/logo/reset")
async def settings_logo_reset(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    try:
        branding.reset()
    except OSError as e:
        return _redirect_with_error("/config", f"Logo not reset: {e}.", mux)
    return _redirect_with_notice("/config", "Back to the ODCC logo.", mux)


@app.post("/settings/theme")
async def settings_theme(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    choice = str(form.get("theme") or "")
    try:
        theme.save(choice)
    except ValueError:
        return _redirect_with_error("/config", "Theme not changed: unknown theme.", mux)
    except OSError as e:
        return _redirect_with_error("/config", f"Theme not changed: cannot store it ({e}).", mux)
    return _redirect_with_notice("/config", f"Theme changed to {theme.PRESETS[choice][0]}.", mux)


@app.post("/settings/bauer")
async def settings_bauer(request: Request):
    """Where Bauer stream keys are harvested from. Test fetches a key from the URL entered."""
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    url = str(form.get("harvest_url") or "").strip() or DEFAULT_HARVEST_URL
    if not re.match(r"^https?://\S+$", url):
        return _redirect_with_error("/config", "Bauer harvest URL not changed: it must be an http:// or "
                                    "https:// address.", mux)
    if form.get("action") == "test":
        try:
            key = await run_in_threadpool(fetch_skey, url)
        except StreamKeyError as e:
            return _redirect_with_error("/config", _short(f"Bauer harvest URL test failed: {e}."), mux)
        return _redirect_with_notice("/config", f"Bauer harvest URL works: it gave the skey {key}.", mux)
    if url == harvest_url(project):
        return _redirect_with_notice("/config", "Bauer harvest URL unchanged.", mux)
    bauer = project.setdefault("bauer", {})
    if url == DEFAULT_HARVEST_URL:
        bauer.pop("harvest_url", None)
    else:
        bauer["harvest_url"] = url
    save_project(PROJECT, project)
    return _redirect_with_notice("/config", "Bauer harvest URL saved. Encoders with the Bauer stream key on "
                                 "restart once to take it up.", mux)


@app.get("/services/edit/{index}", response_class=HTMLResponse)
def service_edit_page(index: int, request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    if index < 0 or index >= len(mux["services"]):
        return RedirectResponse("/services", status_code=303)
    service = mux["services"][index]
    return templates.TemplateResponse(request, "service_edit.html", {
        "project": project,
        "mux": mux,
        "service": service,
        "primary": find_primary(mux["services"], service),
        "primaries": _primary_choices(mux, service),
        "has_secondaries": bool(secondaries_of(mux["services"], service)),
        "server_timezone": _server_timezone(),
        "feed_host": _feed_host(request, project),
        "index": index,
        "page": "services",
    })


def _feed_host(request, project):
    """The address an external encoder sends to: the fixed server address, else the one in use."""
    return txm.server_ip_setting(project) or request.url.hostname or "<this server>"


def _apply_encoder_choice(s, form):
    """Built-in or external encoder, from the service form's Encoder dropdown."""
    enc = s.get("encoder") or {}
    if form.get("encoder_kind") == "external":
        enc["external"] = True
    else:
        enc.pop("external", None)
    # Ports are ODCC's business now: the encoder always sends to the service's input.
    enc.pop("output_url", None)
    s.pop("output_url", None)
    s["encoder"] = enc


EXTERNAL_RECONFIG_ERROR = ("Bitrate schedule: an external encoder can't follow scheduled bitrate changes, "
                           "so this service can't have bitrate slots. Remove them, or use the ODCC encoder.")


def _server_timezone():
    from datetime import datetime
    return datetime.now().astimezone().tzname() or "server local time"


def _schedule_from_form(form):
    """The schedule from the editor's fields (slot_start_N, slot_days_N, ...). Raises ScheduleError."""
    rows = sorted({int(m.group(1)) for key in form.keys() for m in [re.match(r"slot_start_(\d+)$", key)] if m})
    slots = []
    for i in rows:
        start = str(form.get(f"slot_start_{i}") or "").strip()
        end = str(form.get(f"slot_end_{i}") or "").strip()
        days = form.getlist(f"slot_days_{i}")
        if not (start or end or days):
            continue  # an empty row
        slots.append({
            "days": days,
            "start": start,
            "end": end,
            "every_weeks": form.get(f"slot_every_{i}") or 1,
            "from": form.get(f"slot_from_{i}") or "",
            "until": form.get(f"slot_until_{i}") or "",
        })
    return normalize_schedule({"always_on": form.get("schedule_always_on") == "on", "slots": slots})


def _reconfig_from_form(form, service):
    """Bitrate slots (rslot_*_N) and off-air shrinking (offair_enabled) from the form. Raises ReconfigError."""
    rows = sorted({int(m.group(1)) for key in form.keys() for m in [re.match(r"rslot_start_(\d+)$", key)] if m})
    slots = []
    for i in rows:
        start = str(form.get(f"rslot_start_{i}") or "").strip()
        end = str(form.get(f"rslot_end_{i}") or "").strip()
        days = form.getlist(f"rslot_days_{i}")
        if not (start or end or days):
            continue  # an empty row
        slots.append({
            "days": days,
            "start": start,
            "end": end,
            "every_weeks": form.get(f"rslot_every_{i}") or 1,
            "from": form.get(f"rslot_from_{i}") or "",
            "until": form.get(f"rslot_until_{i}") or "",
            "bitrate": form.get(f"rslot_bitrate_{i}"),
            "protection_profile": form.get(f"rslot_profile_{i}"),
            "protection": form.get(f"rslot_protection_{i}"),
        })
    raw = {"slots": slots}
    if form.get("offair_enabled") == "on":
        raw["off_air"] = True
    return normalize_reconfig(raw, service)


def _primary_choices(mux, service=None):
    """Services a service can be a secondary component of: every primary but itself."""
    return [p for p in primaries(mux["services"]) if p is not service]


def _apply_role_and_schedule(s, form, mux):
    """Secondary component flag, primary, and on-air schedule from the form.

    Returns an error message, or None. Nothing is saved on error."""
    try:
        s["schedule"] = _schedule_from_form(form)
    except ScheduleError as e:
        return f"Schedule {e}."
    if form.get("is_secondary") == "on":
        primary = None
        try:
            n = int(form.get("primary"))
            primary = next((p for p in _primary_choices(mux, s) if p.get("number") == n), None)
        except (TypeError, ValueError):
            pass
        if primary is None:
            return "Pick the primary service this secondary component belongs to."
        if secondaries_of(mux["services"], s):
            return ("This service has secondary components of its own, so it can't become one. "
                    "Move or delete them first.")
        s["primary"] = primary["number"]
        # A primary with secondary components can't be dropped from the ensemble off air.
        prc = primary.get("reconfig") or {}
        if prc.pop("off_air", None) is not None and not prc.get("slots"):
            primary.pop("reconfig", None)
        s["name"] = str(s.get("name") or "")[:LABEL_MAX]
        # Radios take these from the primary service.
        for key in ("service_id", "pty", "language"):
            s.pop(key, None)
        # Old fields from early builds of this branch.
        for key in ("fallback_url", "offair_text"):
            s.pop(key, None)
    else:
        s.pop("primary", None)
        s["service_id"] = form.get("service_id") or s.get("service_id") or _next_service_id(mux["services"])
        s["pty"] = int(form.get("pty") or s.get("pty", 10))
        s["language"] = int(form.get("language") or s.get("language", 9))
    return None


@app.post("/services/save/{index}")
async def service_save(index: int, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)

    if index < 0 or index >= len(mux["services"]):
        return _redirect("/services", mux)

    s = mux["services"][index]
    s["name"] = form.get("name", s["name"])
    s["shortlabel"] = form.get("shortlabel", s["shortlabel"])[:8]
    s["bitrate"] = int(form.get("bitrate", s["bitrate"]))
    s["protection"] = int(form.get("protection", s["protection"]))
    error = _apply_role_and_schedule(s, form, mux)
    if error:
        return _redirect_with_error(f"/services/edit/{index}", error, mux)
    if "encoder_kind" in form:
        _apply_encoder_choice(s, form)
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

    if form.get("reconfig_form"):
        # After the mode and protection above: the sizes are checked against them.
        try:
            rc = _reconfig_from_form(form, s)
        except ReconfigError as e:
            return _redirect_with_error(f"/services/edit/{index}", f"Bitrate schedule: {e}.", mux)
        if not can_drop(mux, s):
            rc.pop("off_air", None)     # greyed out on the form: a primary with secondary components
        if rc["slots"] or rc.get("off_air"):
            s["reconfig"] = rc
        else:
            s.pop("reconfig", None)
    if is_external(s) and (s.get("reconfig") or {}).get("slots"):
        return _redirect_with_error(f"/services/edit/{index}", EXTERNAL_RECONFIG_ERROR, mux)

    # Nothing is saved unless the service validates, so the changes above are discarded on error.
    error = service_config_error(s) or _host_error(project)
    if error:
        return _redirect_with_error(f"/services/edit/{index}", error, mux)

    save_project(PROJECT, project)
    return _redirect("/services", mux)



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


def _next_zmq_port(project):
    # Inputs of every ensemble's ODR-DabMux share the host, so the port must be free host-wide.
    return suggest_input_port(project)


@app.get("/services/new", response_class=HTMLResponse)
def service_new_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    return templates.TemplateResponse(request, "service_new.html", {
        "project": project,
        "mux": mux,
        "primaries": _primary_choices(mux),
        "server_timezone": _server_timezone(),
        "next_service_id": _next_service_id(mux["services"]),
        "next_zmq_port": _next_zmq_port(project),
        "feed_host": _feed_host(request, project),
        "page": "services",
    })


@app.post("/services/new/save")
async def service_new_save(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)
    next_port = _next_zmq_port(project)
    new_url = "/services/new"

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
        return _redirect_with_error(new_url, error, mux)

    service = {
        "number": new_service_number(project),
        "name": form.get("name", "New Service"),
        "shortlabel": form.get("shortlabel", "NEWSRV")[:8],
        "service_id": form.get("service_id", _next_service_id(mux["services"])),
        "bitrate": int(form.get("bitrate", 96)),
        "protection": int(form.get("protection", 3)),
        "pty": int(form.get("pty", 10)),
        "language": int(form.get("language", 9)),
        "zmq_port": next_port,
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
            "autostart": False,
            "restart_on_fault": True,
            "limiter_enabled": False,
        },
    }
    error = _apply_role_and_schedule(service, form, mux)
    if error:
        return _redirect_with_error(new_url, error, mux)
    _apply_encoder_choice(service, form)
    primary = find_primary(mux["services"], service)
    if primary:
        # Listed under its primary on the Services page.
        mux["services"].insert(insert_position(mux["services"], primary), service)
    else:
        mux["services"].append(service)

    error = _host_error(project)
    if error:
        return _redirect_with_error(new_url, error, mux)
    save_project(PROJECT, project)
    return _redirect("/services", mux)


@app.post("/services/delete/{index}")
async def service_delete(index: int, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)
    if 0 <= index < len(mux["services"]):
        service = mux["services"][index]
        children = [] if is_secondary(service) else secondaries_of(mux["services"], service)
        if children:
            names = ", ".join(c.get("name") or "unnamed" for c in children)
            return _redirect_with_error("/services", f"Delete the secondary components of "
                                        f"{service.get('name')} first: {names}.", mux)
        mux["services"].pop(index)
        save_project(PROJECT, project)
    return _redirect("/services", mux)



@app.get("/encoders", response_class=HTMLResponse)
def encoders_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    status_text = supervisor_status_text()
    return templates.TemplateResponse(request, "encoders.html", {
        "project": project,
        "mux": mux,
        "invalid_services": invalid_services(project),
        "encoder_states": encoder_states(project, status_text, k),
        "feed_host": _feed_host(request, project),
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


def _encoder_command(enc, port, harvest=DEFAULT_HARVEST_URL):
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
        if enc.get("stream_key"):
            source = f"$(odcc_streamkey.sh -u {source} -H {harvest})"  # keyed URL is built at each start
        cmd += ["-v", source, "-C", str(enc.get("vlc_cache", 3000))]

    cmd += _encoder_codec_args(enc.get("codec"))
    cmd += dabmode_args(enc.get("codec"), enc.get("channels", 2), enc.get("stereo_mode"))
    cmd += ["-b", str(enc.get("bitrate", 96))]
    cmd += ["-c", str(enc.get("channels", 2))]
    cmd += ["-r", str(enc.get("sample_rate", 48000))]
    cmd += ["-o", f"tcp://127.0.0.1:{port}"]

    return shlex.join(cmd)


@app.get("/encoders/edit/{index}", response_class=HTMLResponse)
def encoder_edit_page(index: int, request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    if index < 0 or index >= len(mux["services"]):
        return _redirect("/encoders", mux)

    service = mux["services"][index]
    enc = service.get("encoder", _default_encoder(service))
    number = service_number(service)
    shown = enc
    if timeshift.active(service):
        # The encoder reads the timeshift player; the recorder uses the source and stream key.
        shown = {**enc, "source_url": timeshift.player_url(number), "stream_key": False}
    command = _encoder_command(shown, input_port(service, number), harvest_url(project))

    return templates.TemplateResponse(request, "encoder_edit.html", {
        "project": project,
        "mux": mux,
        "service": service,
        "enc": enc,
        "command": command,
        "feed_host": _feed_host(request, project),
        "index": index,
        "number": number,
        "timeshift": timeshift.settings(service),
        "timeshift_default_dir": timeshift.DEFAULT_ROOT.as_posix(),
        "timeshift_program": timeshift.program_name(number),
        "page": "encoders",
    })


@app.post("/encoders/save/{index}")
async def encoder_save(index: int, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    k, mux = _select(request, project, form)

    if index < 0 or index >= len(mux["services"]):
        return _redirect("/encoders", mux)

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
        "autostart": form.get("autostart", "true") == "true",
        "restart_on_fault": form.get("restart_on_fault", "true") == "true",
        "limiter_enabled": bool((service.get("encoder") or {}).get("limiter_enabled", False)),
        "stream_key": form.get("stream_key", "false") == "true",
    }

    if is_external(service):
        enc["external"] = True      # set on the service's page, not here
    try:
        service["timeshift"] = timeshift.normalize(
            form.get("timeshift_enabled") == "true", form.get("timeshift_hours"),
            form.get("timeshift_minutes"), form.get("timeshift_switch", "top_of_hour"),
            form.get("timeshift_dir", ""))
    except ValueError as exc:
        return _redirect_with_error(f"/encoders/edit/{index}", str(exc), mux)
    service["encoder"] = enc
    service["bitrate"] = enc["bitrate"]
    service["channels"] = enc["channels"]
    service.pop("output_url", None)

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
        return _redirect_with_error(f"/encoders/edit/{index}", error, mux)

    save_project(PROJECT, project)
    return _redirect("/encoders", mux)


@app.get("/config-files", response_class=HTMLResponse)
def config_files_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    path = _mux_conf_file(k, mux)
    conf = path.read_text(errors="ignore") if path.exists() else f"{path.name} not found"
    size = path.stat().st_size if path.exists() else 0
    return templates.TemplateResponse(request, "config_files.html", {
        "project": project,
        "mux": mux,
        "conf": conf,
        "conf_file": str(path),
        "size": size,
        "page": "configfiles",
    })


@app.post("/config-files/import")
async def config_files_import(request: Request):
    form = await request.form()
    project_file = PROJECT
    project = load_project(project_file)
    k, mux = _select(request, project, form)
    source = _mux_conf_file(k, mux)
    if not source.exists():
        return _redirect_with_error("/config-files", f"{source} not found.", mux)

    parsed = parse_dabmux_conf(source)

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
        enc.setdefault("autostart", False)
        enc.setdefault("restart_on_fault", True)
        enc.setdefault("limiter_enabled", False)
        enc["bitrate"] = int(service.get("bitrate", 96))
        service["encoder"] = enc

    # Imported services are new: give them fresh numbers, never a deleted service's.
    migrate_project(project)
    # Secondary components name their primary by number, which they only have now.
    imported = mux.get("services", [])
    for service in imported:
        ref = service.pop("primary_ref", None)
        if ref is not None:
            service["primary"] = imported[ref]["number"]

    if mux.get("ecc", "").lower() == "0xe3":
        mux["country"] = "Netherlands"
        mux["itu_code"] = "HOL"
        mux["country_id"] = "0x8"

    error = _host_error(project)
    if error:
        return _redirect_with_error("/config-files", f"Import refused: {error}", mux)
    save_project(project_file, project)
    return _redirect("/multiplex", mux)


@app.get("/validator", response_class=HTMLResponse)
def validator_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    path = _mux_conf_file(k, mux)
    result = analyze_dabmux_conf(path, mux.get("ecc"), mux.get("country"))
    return templates.TemplateResponse(request, "validator.html", {
        "project": project,
        "mux": mux,
        "conf_file": str(path),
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
def api_audio_levels(request: Request):
    # The stats receiver keys levels by service number (radioN); the pages count services
    # by position in the selected ensemble, so translate.
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    levels = read_audio_levels()
    out = {}
    for pos, service in enumerate(mux.get("services", []), 1):
        level = levels.get(str(service_number(service)))
        if level is not None:
            out[str(pos)] = level
    return out


@app.get("/pad", response_class=HTMLResponse)
def pad_sls_page(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    return templates.TemplateResponse(request, "pad_sls.html", {
        "page": "pad",
        "project": project,
        "mux": mux,
    })


@app.get("/now-playing", response_class=HTMLResponse)
def now_playing_page(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    return templates.TemplateResponse(request, "now_playing.html", {
        "page": "now-playing",
        "project": project,
        "mux": mux,
        "data": _now_playing_data(mux),
    })


def _now_playing_data(mux):
    data = now_playing(mux)
    data["listen"] = listen.availability(mux)
    return data


@app.get("/api/now-playing")
def api_now_playing(request: Request):
    """What each station of the selected ensemble (?mux=) is playing, for the Now Playing page."""
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    return _now_playing_data(mux)


@app.get("/api/listen/{mux_id}/{number}/stream.aac")
async def api_listen(mux_id: str, number: int):
    """A station's audio as broadcast (AAC), relayed from EDInbark's stream server: see core/listen.py."""
    project = load_project(PROJECT)
    k = mux_index(project, mux_id)
    mux = project["multiplexes"][k] if k is not None else None
    service = listen.find_station(mux, number) if mux else None
    if service is None:
        return JSONResponse({"error": "No such station."}, status_code=404)
    if listen.is_secondary(service):
        return JSONResponse({"error": "A secondary component can't be listened to on its own."}, status_code=409)
    path = listen.stream_path(mux, service)
    if path is None:
        return JSONResponse({"error": "The ensemble's EDI TCP output is off."}, status_code=409)

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(listen.STREAM_HOST, listen.STREAM_PORT), listen.CONNECT_TIMEOUT)
    except (OSError, asyncio.TimeoutError):
        return JSONResponse({"error": "The EDInbark stream server is not running."}, status_code=502)
    try:
        # HTTP/1.0: the stream server then sends the endless body as is, ended by closing.
        writer.write(f"GET {path} HTTP/1.0\r\nHost: {listen.STREAM_HOST}\r\n\r\n".encode("ascii"))
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), listen.HEADER_TIMEOUT)
        parts = head.split(b"\r\n", 1)[0].split()
        status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 502
        if status != 200:
            body = await asyncio.wait_for(reader.read(4096), 2)
            writer.close()
            return JSONResponse({"error": listen.error_text(status, body)}, status_code=502 if status < 400 else status)
    except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        writer.close()
        return JSONResponse({"error": "The stream server did not answer in time."}, status_code=504)

    chunked = b"transfer-encoding: chunked" in head.lower()

    async def relay():
        try:
            while True:
                if chunked:
                    size = int((await reader.readline()).split(b";")[0].strip() or b"0", 16)
                    if size == 0:
                        break
                    chunk = await reader.readexactly(size)
                    await reader.readline()
                else:
                    chunk = await reader.read(listen.CHUNK)
                    if not chunk:
                        break
                yield chunk
        except (OSError, ValueError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    return StreamingResponse(relay(), media_type="audio/aac",
                             headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"})


def _service_by_number(project, number):
    return next((s for _, _, s in all_services(project) if service_number(s) == number), None)


@app.get("/api/timeshift/{number}")
def api_timeshift(number: int):
    """The station's timeshift: settings, recording, playback position and disk use."""
    service = _service_by_number(load_project(PROJECT), number)
    if service is None:
        return JSONResponse({"ok": False, "error": f"no service radio{number}"}, status_code=404)
    return {"ok": True, "now": time.time(), **timeshift.read_status(service, number)}


@app.post("/api/timeshift/{number}/clear")
def api_timeshift_clear(number: int):
    """Delete a station's recording. Only while its timeshift is off (the recorder isn't using it)."""
    service = _service_by_number(load_project(PROJECT), number)
    if service is None:
        return JSONResponse({"ok": False, "error": f"no service radio{number}"}, status_code=404)
    if timeshift.settings(service)["enabled"]:
        return JSONResponse({"ok": False, "error": "Turn the timeshift off (and save) before deleting its recording."},
                            status_code=409)
    return {"ok": True, "freed": timeshift.clear_buffer(service, number)}


@app.get("/api/station-art/{number}")
@app.get("/api/now-playing/logo/{number}")      # its older name
def api_station_art(number: int):
    """A station's own picture (core/station_art.py), for any page that shows the station."""
    path = station_art.current(number)
    if path is None:
        return Response(status_code=404)
    # The URL carries the file's mtime, so it can be cached for long.
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/pad/album-art/{number}/image")
def api_album_art_image(number: int):
    path = album_art.display_path(number)
    if not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/pad/album-art")
def api_album_art_settings():
    project = load_project(PROJECT)
    return {"provider": album_art.provider(project), "providers": album_art.PROVIDERS}


@app.post("/api/pad/album-art")
async def api_album_art_provider(request: Request):
    """Where album art is looked up, for every station."""
    data = await request.json()
    choice = str(data.get("provider") or "")
    if choice not in album_art.PROVIDERS:
        return JSONResponse({"ok": False, "error": "unknown album art source"}, status_code=400)
    project = load_project(PROJECT)
    project.setdefault("pad", {})["album_art_provider"] = choice
    save_project(PROJECT, project)
    return {"ok": True, "provider": choice}


@app.post("/api/pad/album-art/{number}")
async def api_album_art_station(number: int, request: Request):
    """A station's album art switches: look it up, and add it to the slideshow."""
    data = await request.json()
    project = load_project(PROJECT)
    service = next((s for _, _, s in all_services(project) if service_number(s) == number), None)
    if service is None:
        return JSONResponse({"ok": False, "error": "no such station"}, status_code=404)
    album_art.set_station(service, data.get("lookup"), data.get("slideshow"))
    save_project(PROJECT, project)
    return {"ok": True, **album_art.station_settings(service)}


@app.post("/api/pad/bbc/{number}")
async def api_pad_bbc(number: int, request: Request):
    """A station's BBC metadata workaround checkbox (core/bbc_metadata.py)."""
    data = await request.json()
    project = load_project(PROJECT)
    service = _service_by_number(project, number)
    if service is None:
        return JSONResponse({"ok": False, "error": "no such station"}, status_code=404)
    bbc_metadata.set_station(service, data.get("enabled"))
    save_project(PROJECT, project)
    return {"ok": True, **bbc_metadata.station_settings(service)}


@app.get("/api/pad/services")
def api_pad_services(request: Request):
    """Every station's PAD state; with ?mux=<ensemble id>, only that ensemble's stations."""
    services = list_pad_services()
    mux_id = request.query_params.get("mux")
    if not mux_id:
        return services
    project = load_project(PROJECT)
    k = mux_index(project, mux_id)
    if k is None:
        return []
    numbers = {service_number(s) for s in project["multiplexes"][k].get("services") or []}
    return [s for s in services if s.get("id") in numbers]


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


# DLS rotation settings: central feeds/weather in project["dls"], per station in service["dls"].
# The metadata engine picks up changes to project.json within a second.
def _dls_central(project):
    try:
        return normalize_central(project.get("dls"))
    except ValueError:
        return {"feeds": [], "weather": []}


@app.get("/api/dls/config")
def api_dls_config():
    project = load_project(PROJECT)
    central = _dls_central(project)
    stations = [{
        "id": service_number(s),
        "name": s.get("name") or s.get("label") or f"Radio {service_number(s)}",
        "settings": station_settings(s, central),
    } for _, _, s in all_services(project)]
    return {"central": central, "stations": stations, "dls_max": DLS_MAX}


@app.post("/api/dls/central")
async def api_dls_central(request: Request):
    data = await request.json()
    try:
        central = normalize_central(data)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    project = load_project(PROJECT)
    project["dls"] = central
    # Stations drop references to feeds or locations that no longer exist.
    for _, _, s in all_services(project):
        if s.get("dls"):
            s["dls"] = station_settings(s, central)
    save_project(PROJECT, project)
    return {"ok": True, "central": central}


@app.post("/api/dls/station/{number}")
async def api_dls_station(number: int, request: Request):
    data = await request.json()
    project = load_project(PROJECT)
    service = next((s for _, _, s in all_services(project) if service_number(s) == number), None)
    if service is None:
        return JSONResponse({"ok": False, "error": f"no service radio{number}"}, status_code=404)
    try:
        settings = normalize_station(data, _dls_central(project))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    service["dls"] = settings
    save_project(PROJECT, project)
    return {"ok": True, "settings": settings}


@app.get("/visuals", response_class=HTMLResponse)
def visuals_page(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    return templates.TemplateResponse(request, "visuals.html", {
        "project": project,
        "mux": mux,
        "data": ensemble_visuals(mux),
        "page": "visuals",
    })


@app.get("/api/visuals")
def api_visuals(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    return ensemble_visuals(mux)


# --- transmitters (EasyDABv2), see core/transmitters.py -----------------------------------

def _tx_public(tx):
    """A transmitter as the browser may see it: never the password."""
    return {k: v for k, v in tx.items() if k != "password"} | {"has_password": bool(tx.get("password"))}


@app.get("/transmission", response_class=HTMLResponse)
def transmission_page(request: Request):
    project = load_project(PROJECT)
    labels = {m["id"]: f"{m.get('label')} · {m.get('channel')}" for m in project["multiplexes"]}
    # No "mux": everything here covers all ensembles, so the top bar has no ensemble drop-down.
    return templates.TemplateResponse(request, "transmission.html", {
        "project": project,
        "txs": [_tx_public(t) for t in txm.transmitters(project)],
        "mux_labels": labels,
        "server_ip": txm.server_ip_setting(project) or "",
        "page": "transmission",
        "error": request.query_params.get("error"),
        "notice": request.query_params.get("notice"),
    })


@app.post("/transmission/server")
async def transmission_server(request: Request):
    """The ODCC server address transmitters connect to; blank for automatic."""
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    value = str(form.get("server_ip") or "").strip()
    if value:
        try:
            value = str(ipaddress.IPv4Address(value))
        except ValueError:
            return _redirect_with_error("/transmission", f"'{value}' is not an IPv4 address (the transmitters "
                                        "only take IPv4).", mux)
    project.setdefault("transmission", {})["server_ip"] = value or None
    save_project(PROJECT, project)
    return _redirect_with_notice("/transmission", f"Server address set to {value or 'automatic'}. It is written to a "
                                 "transmitter the next time its settings are applied.", mux)


def _tx_from_form(form, tx, project):
    """Name, host, login and ensemble from the add/edit form. Returns an error or None."""
    name = str(form.get("name") or "").strip()
    host = str(form.get("host") or "").strip()
    if not name:
        return "Give the transmitter a name."
    error = txm.host_error(host)
    if error:
        return f"Address: {error}."
    others = [t for t in txm.transmitters(project) if t is not tx]
    if any(t.get("host", "").lower() == host.lower() for t in others):
        return f"{host} is already added."
    mux_id = str(form.get("mux") or "").strip() or None
    if mux_id and mux_index(project, mux_id) is None:
        return "That ensemble doesn't exist."
    tx["name"] = name[:40]
    tx["host"] = host
    tx["username"] = str(form.get("username") or "").strip() or txm.DEFAULT_USERNAME
    password = str(form.get("password") or "")
    if password or "password" not in tx:
        tx["password"] = password or txm.DEFAULT_PASSWORD       # blank on edit: keep the stored one
    tx["mux"] = mux_id
    tx.setdefault("settings", None)
    return None


@app.post("/transmitters/new")
async def transmitter_new(request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    tx = {"id": txm.new_id(project)}
    error = _tx_from_form(form, tx, project)
    if error:
        return _redirect_with_error("/transmission", error, mux)
    txm.transmitters(project).append(tx)
    save_project(PROJECT, project)
    return await _tx_after_assign(project, tx, None, f"Transmitter {tx['name']} added.", mux)


@app.post("/transmitters/save/{tx_id}")
async def transmitter_save(tx_id: str, request: Request):
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    tx = txm.find(project, tx_id)
    if tx is None:
        return _redirect_with_error("/transmission", "No such transmitter.", mux)
    old = dict(tx)
    error = _tx_from_form(form, tx, project)
    if error:
        return _redirect_with_error("/transmission", error, mux)
    txm.forget_status(old)
    save_project(PROJECT, project)
    return await _tx_after_assign(project, tx, old.get("mux"), f"Transmitter {tx['name']} saved.", mux)


async def _tx_after_assign(project, tx, old_mux_id, done, mux):
    """A transmitter newly assigned to an ensemble takes on that ensemble's settings at once: its
    frequency and its ETI source (this server, the ensemble's ZMQ output port), plus the
    transmitter's own saved power, DAC current and TII if it has them. The board restarts.
    Moving it to "Not assigned", or saving it on the same ensemble, writes nothing."""
    if not tx.get("mux") or tx["mux"] == old_mux_id:
        return _redirect_with_notice("/transmission", done, mux)
    target = project["multiplexes"][mux_index(project, tx["mux"])]
    try:
        written = await _tx_write(project, tx, target)
    except txm.TransmitterError as e:
        return _redirect_with_error("/transmission", f"{done} Assigned to {target.get('label')}, but its settings "
                                    f"could not be written to the transmitter: {e}. Use Save and apply on the "
                                    "Multiplex page once that is sorted out.", mux)
    if not written:
        return _redirect_with_notice("/transmission", f"{done} It already had {target.get('label')}'s settings: "
                                     "nothing written.", mux)
    return _redirect_with_notice("/transmission", f"{done} {target.get('label')}'s settings were written to it, "
                                 "and it is restarting (off air for a few seconds).", mux)


@app.post("/transmitters/delete/{tx_id}")
async def transmitter_delete(tx_id: str, request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    tx = txm.find(project, tx_id)
    if tx is not None:
        txm.transmitters(project).remove(tx)
        save_project(PROJECT, project)
    return _redirect_with_notice("/transmission", "Transmitter removed from ODCC (the board itself is unchanged).", mux)


def _tx_back(mux):
    return "/multiplex"       # no #fragment: _redirect appends the ?notice= query after the URL


@app.post("/transmitters/settings/{tx_id}")
async def transmitter_settings(tx_id: str, request: Request):
    """Save a transmitter's settings in the project (Multiplex page). With apply=1, write them
    and the ensemble's frequency to the board too, which reboots it."""
    form = await request.form()
    project = load_project(PROJECT)
    _, mux = _select(request, project, form)
    tx = txm.find(project, tx_id)
    if tx is None or tx.get("mux") != mux.get("id"):
        return _redirect_with_error("/multiplex", "That transmitter isn't assigned to this ensemble.", mux)
    try:
        tx["settings"] = txm.normalize_settings(form)
    except ValueError as e:
        return _redirect_with_error("/multiplex", f"{tx['name']}: {e}.", mux)
    save_project(PROJECT, project)
    if not form.get("apply"):
        return _redirect_with_notice(_tx_back(mux), f"{tx['name']}: settings saved (not yet sent to the transmitter).", mux)

    try:
        written = await _tx_write(project, tx, mux)
    except txm.TransmitterError as e:
        return _redirect_with_error("/multiplex", f"{tx['name']}: not applied: {e}.", mux)
    if not written:
        return _redirect_with_notice(_tx_back(mux), f"{tx['name']} already had these settings: nothing written.", mux)
    return _redirect_with_notice(_tx_back(mux), f"{tx['name']}: written, and the board is restarting "
                                 "(off air for a few seconds).", mux)


@app.get("/api/transmitters/status")
def api_transmitter_status(request: Request):
    """Live status of every transmitter, or with ?scope=mux of the selected ensemble's."""
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    txs = txm.of_mux(project, mux) if request.query_params.get("scope") == "mux" else txm.transmitters(project)
    fresh = request.query_params.get("fresh") == "1"
    if fresh:
        for t in txs:
            txm.forget_status(t)
    return txm.read_statuses(txs)


@app.get("/api/capacity")
def api_capacity(request: Request):
    project = load_project(PROJECT)
    k, _ = _select(request, project)
    return get_capacity_summary(k, project)

@app.get("/api/system")
def api_system():
    return system_info()


@app.get("/api/status")
def api_status(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    capacity = get_capacity_summary(k, project)
    return {
        "system": system_info(),
        "mux": {
            "label": mux.get("label", ""),
            "shortlabel": mux.get("shortlabel", ""),
            "channel": mux.get("channel", ""),
            "services": len(mux["services"]),
            "id": mux_name(mux),
            "program": program_name(mux),
            "capacity_used": capacity["used"],
            "capacity_total": capacity["total"],
            "capacity_free": capacity["free"],
        },
        "supervisor": supervisor_status(),
    }


@app.post("/generate")
def generate():
    # Writes every ensemble's dabmux-<id>.conf (all of them: they share ports and the supervisor config).
    tool="/home/odr/opendab-control-center/scripts/odcc_mux_sync_once.py"
    r=subprocess.run(["/home/odr/opendab-control-center/venv/bin/python", tool], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        return _redirect_with_error("/config", _short("Mux sync: " + r.stdout))
    return _redirect_with_notice("/config", _short(r.stdout))

@app.get("/preview/dabmux.conf", response_class=PlainTextResponse)
def preview_dabmux(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    return generate_dabmux(mux)


def _back(request, fallback="/"):
    """Where a start/stop/restart button was pressed (same host only), else the dashboard."""
    ref = request.headers.get("referer", "")
    base = str(request.base_url)
    return ref[len(base) - 1:] if ref.startswith(base) else fallback


@app.post("/start/{name}")
def start(name: str, request: Request):
    return _redirect_with_notice(_back(request).split("?")[0], _short(f"{name}: {supervisor_action('start', name)}"))


@app.post("/stop/{name}")
def stop(name: str, request: Request):
    return _redirect_with_notice(_back(request).split("?")[0], _short(f"{name}: {supervisor_action('stop', name)}"))


@app.post("/restart/{name}")
def restart(name: str, request: Request):
    return _redirect_with_notice(_back(request).split("?")[0], _short(f"{name}: {supervisor_action('restart', name)}"))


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

# audio-gain.json is keyed by service number (the gain manager matches it to odcc-audioenc-radioN);
# the encoders page counts services by position, so these two routes translate.
@app.get("/api/audioenc/gains")
def odcc_audioenc_gains(request: Request):
    project = load_project(PROJECT)
    k, mux = _select(request, project)
    gains = _odcc_load_gains()
    services = mux.get("services", [])
    return _ODCCGainJSONResponse({
        str(pos): gains[str(service_number(s))]
        for pos, s in enumerate(services, 1) if str(service_number(s)) in gains})

@app.post("/api/audioenc/gain/{service_index}")
def odcc_audioenc_gain(service_index: int, request: Request, payload: dict = Body(...)):
    project = load_project(PROJECT)
    k, _ = _select(request, project)
    number = number_at(project, service_index, k)
    if number is None:
        return _ODCCGainJSONResponse({"ok": False, "error": "invalid service index"}, status_code=400)
    try:
        gain = round(float(payload.get("gain", 0.0)), 1)
    except Exception:
        return _ODCCGainJSONResponse({"ok": False, "error": "invalid gain"}, status_code=400)
    gain = max(-20.0, min(6.0, gain))
    gains = _odcc_load_gains()
    gains[str(number)] = gain
    _odcc_save_gains(gains)
    return _ODCCGainJSONResponse({"ok": True, "service_index": service_index, "gain": gain})
# === END ODCC v0.35 AUDIO GAIN API ===

# === ODCC v0.42c PER-SERVICE AUDIO LIMITER API ===
@app.get("/api/audioenc/limiters")
def odcc_audioenc_limiters(request: Request):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    services = mux.get("services", [])
    return _ODCCGainJSONResponse({str(i): bool((s.get("encoder") or {}).get("limiter_enabled", False)) for i, s in enumerate(services, 1)})

@app.post("/api/audioenc/limiter/{service_index}")
def odcc_audioenc_limiter(service_index: int, request: Request, payload: dict = Body(...)):
    project = load_project(PROJECT)
    _, mux = _select(request, project)
    services = mux.get("services", [])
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
