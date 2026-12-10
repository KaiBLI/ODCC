"""Listening to a station from the Now Playing page, through EDInbark's stream server.

EDInbark (https://github.com/KaiBLI/Edinbark) is a separate program: its stream server
(edinbark-stream-server) connects to an ensemble's EDI output, decodes a service (DAB+ or DAB/MP2)
and serves it as a plain AAC stream over HTTP. ODCC only talks to it over HTTP; it is installed with
install-edinbark.sh and runs under supervisor on 127.0.0.1:5991, allowed to read EDI from
127.0.0.1 only.

The browser does not reach the stream server: ODCC relays the stream at
/api/listen/<ensemble>/<station>/stream.aac, so it is same-origin (works on HTTPS too) and the
stream server stays on localhost.

What is heard is what ODR-DabMux puts on air: decoded from the ensemble's EDI TCP output, so that
output must be on (Multiplex page). A secondary component can't be picked: the stream server finds
audio by service ID, and a secondary component shares its primary's.
"""
import json
import time
import urllib.error
import urllib.request

from .components import find_primary, is_secondary, primaries, service_number
from .ensembles import edi_output_enabled, edi_settings

STREAM_HOST = "127.0.0.1"
STREAM_PORT = 5991                # reserved in core/ensembles.py
EDI_HOST = "127.0.0.1"          # ODR-DabMux runs on this host
HEALTH_TTL = 15                  # seconds a health check result is kept
CONNECT_TIMEOUT = 3
HEADER_TIMEOUT = 15              # the stream server waits up to 10 s for a newly connected ensemble
CHUNK = 16384

_health = {"at": 0.0, "ok": False}
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def edi_port(mux):
    """The ensemble's EDI TCP output port, or None when that output is off."""
    if not edi_output_enabled(mux):
        return None
    port = edi_settings(mux)["tcp_port"]
    try:
        port = int(str(port).strip())
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def service_sid(mux, service):
    """The DAB service ID (int) ODR-DabMux broadcasts service under, as core/dabmux.py writes it."""
    services = mux.get("services") or []
    if is_secondary(service):
        service = find_primary(services, service)
        if service is None:
            return None
    for idx, p in enumerate(primaries(services), start=1):
        if p is service:
            value = p.get("service_id", hex(0x8030 + idx))
            try:
                return int(str(value), 0)
            except ValueError:
                return None
    return None


def find_station(mux, number):
    for s in mux.get("services") or []:
        if service_number(s) == number:
            return s
    return None


def stream_path(mux, service):
    """The stream server's path for service's audio, or None when it has none."""
    port, sid = edi_port(mux), service_sid(mux, service)
    if port is None or sid is None:
        return None
    return f"/api/v1/sources/{EDI_HOST}/{port}/services/0x{sid:04X}/stream.aac"


def server_ok(now=None):
    """Whether the stream server answers its health check (cached for HEALTH_TTL seconds)."""
    now = time.time() if now is None else now
    if now - _health["at"] < HEALTH_TTL:
        return _health["ok"]
    try:
        with _opener.open(f"http://{STREAM_HOST}:{STREAM_PORT}/api/v1/health", timeout=1) as r:
            ok = r.status == 200
    except (OSError, urllib.error.URLError, ValueError):
        ok = False
    _health.update(at=now, ok=ok)
    return ok


def availability(mux):
    """{"ok", "reason"}: whether stations of this ensemble can be listened to, and if not, why."""
    if edi_port(mux) is None:
        return {"ok": False, "reason": "Listening needs the ensemble's EDI TCP output: switch it on on the Multiplex page."}
    if not server_ok():
        return {"ok": False, "reason": "The EDInbark stream server is not running: install it with install-edinbark.sh."}
    return {"ok": True, "reason": ""}


def error_text(status, body):
    """A readable message from the stream server's error response."""
    try:
        message = json.loads(body.decode("utf-8", "replace")).get("error")
    except (ValueError, AttributeError):
        message = None
    return message or f"stream server answered {status}"
