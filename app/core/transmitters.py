"""EasyDABv2 transmitters (modulators): the units, their assignment to an ensemble, and the
client that reads and writes them.

The client is ported from KaiBLI/ha-dabtx (custom_components/hadabtx/api.py), made synchronous
for ODCC (urllib, no extra dependencies). The board's web interface is not a form-based CGI:
its settings are a 222-byte struct in a flash sector, read with GET b_070000 and written back
whole (GET e_070000 erases the sector, POST _070000 writes it, GET r_000000 reboots the board,
which a change needs to take effect). GET s_000000 returns a 14-byte live status block. Every
request uses HTTP Basic auth. The board's HTTP stack serves one connection at a time and refuses
a second, so all requests to one host go through one lock, with short retries.

Writing the settings reboots the board: it is off air for a few seconds.

The board has no RF power meter. "Transmit power" is its output amplitude (0-255, flash byte
31), the digital level into the DAC; with the DAC current (0-255, byte 48) it sets the RF output
level. Both are read back from the flash settings, which are what the board runs on.

In the project: project["transmitters"] = [{"id", "name", "host", "username", "password", "mux"
(the ensemble's id, or None), "settings": {"tii_enabled", "tii_main", "tii_sub", "amplitude",
"dac_current"} or None}]. The transmit frequency is the ensemble's channel.
"""
import base64
import ipaddress
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from .ensembles import mux_ports, zmq_output_enabled

CFG_LEN = 222
SECTOR = "070000"
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin"
STATUS_TTL = 10           # seconds a status read is reused for
TIMEOUT = 6               # seconds per HTTP request
WRITE_TIMEOUT = 15        # seconds for the flash erase, write and read-back
BACKUP_DIR = Path("/home/odr/config/transmitters")   # each board's settings from before a write

# Flash byte 53 <-> the board's source crystal (kHz); they always come as a pair.
SRC_FREQ_BY_BYTE53 = {0x64: 12288, 0x40: 19200, 0x32: 24576, 0x28: 30720}

# TII Main Id (0-69) -> the raw value of flash byte 59. 0 is not in the table: byte 59 = 0
# means TII is off.
TII_PAT = [
    240, 232, 216, 184, 120, 228, 212, 180, 116, 204, 172, 108, 156, 92, 60,
    226, 210, 178, 114, 202, 170, 106, 154, 90, 58, 198, 166, 102, 150, 86,
    54, 142, 78, 46, 30, 225, 209, 177, 113, 201, 169, 105, 153, 89, 57, 197,
    165, 101, 149, 85, 53, 141, 77, 45, 29, 195, 163, 99, 147, 83, 51, 139,
    75, 43, 27, 135, 71, 39, 23, 15,
]

# Band III blocks (EN 300 401 table), Hz.
DAB_BLOCKS = {
    "5A": 174928000, "5B": 176640000, "5C": 178352000, "5D": 180064000,
    "6A": 181936000, "6B": 183648000, "6C": 185360000, "6D": 187072000,
    "7A": 188928000, "7B": 190640000, "7C": 192352000, "7D": 194064000,
    "8A": 195936000, "8B": 197648000, "8C": 199360000, "8D": 201072000,
    "9A": 202928000, "9B": 204640000, "9C": 206352000, "9D": 208064000,
    "10A": 209936000, "10N": 210096000, "10B": 211648000, "10C": 213360000, "10D": 215072000,
    "11A": 216928000, "11N": 217088000, "11B": 218640000, "11C": 220352000, "11D": 222064000,
    "12A": 223936000, "12N": 224096000, "12B": 225648000, "12C": 227360000, "12D": 229072000,
    "13A": 230784000, "13B": 232496000, "13C": 234208000, "13D": 235776000, "13E": 237488000,
    "13F": 239200000,
}
HZ_TO_BLOCK = {hz: block for block, hz in DAB_BLOCKS.items()}

SETTING_LIMITS = {"tii_main": (0, 69), "tii_sub": (0, 23), "amplitude": (0, 255), "dac_current": (0, 255)}

_HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                      r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$")


class TransmitterError(Exception):
    """Any problem talking to a board, or with what it returned."""


# --- the flash struct -------------------------------------------------------------------

def frequency_hz(cfg):
    src = SRC_FREQ_BY_BYTE53.get(cfg[53])
    if src is None:
        return None
    ftw = (cfg[34] << 24) | (cfg[35] << 16) | (cfg[36] << 8) | cfg[37]
    return ftw * (src * 1000 * cfg[53] / 2) / 2 ** 32


def set_frequency(cfg, hz):
    src = SRC_FREQ_BY_BYTE53.get(cfg[53])
    if src is None:
        raise TransmitterError(f"unknown source-clock byte 0x{cfg[53]:02X} at offset 53: "
                               "won't guess the frequency formula")
    ftw = round(hz * 2 ** 33 / (src * 1000 * cfg[53])) & 0xFFFFFFFF
    cfg[34:38] = ftw.to_bytes(4, "big")


def block_of(hz):
    """The Band III block whose centre is within 1 kHz of hz, or None."""
    if hz is None:
        return None
    for block_hz, block in HZ_TO_BLOCK.items():
        if abs(block_hz - hz) < 1000:
            return block
    return None


def tii(cfg):
    raw = cfg[59]
    return {"tii_enabled": raw > 0,
            "tii_main": TII_PAT.index(raw) if raw in TII_PAT else 0,
            "tii_sub": cfg[58] if cfg[58] < 24 else 0}


def connection_mode(cfg):
    return {0x02: "server", 0x04: "client", 0x10: "off"}.get(cfg[28], "unknown")


def decode_config(cfg):
    hz = frequency_hz(cfg)
    return {
        "frequency_hz": round(hz) if hz is not None else None,
        "block": block_of(hz),
        "amplitude": cfg[31],
        "dac_current": cfg[48],
        "eti_remote": f"{ipaddress.IPv4Address(bytes(cfg[22:26]))}:{(cfg[26] << 8) | cfg[27]}",
        "connection_mode": connection_mode(cfg),
        **tii(cfg),
    }


def set_source(cfg, ip, port):
    """Point the board's ETI input at ip:port, as a client (it connects to the mux's ZMQ output)."""
    cfg[22:26] = ipaddress.IPv4Address(ip).packed
    cfg[26:28] = int(port).to_bytes(2, "big")
    cfg[28] = 0x04


def apply_settings(cfg, settings, hz, source=None):
    """Write the settings, the frequency and the ETI source (ip, port) into a copy of the struct;
    returns the copy. settings None leaves the power, DAC current and TII as the board has them;
    hz or source None leave those as they are."""
    out = bytearray(cfg)
    if hz is not None:
        set_frequency(out, hz)
    if source is not None:
        set_source(out, *source)
    if not settings:
        return out
    out[31] = settings["amplitude"]
    out[48] = settings["dac_current"]
    if settings["tii_enabled"]:
        out[59] = TII_PAT[settings["tii_main"]]
        out[58] = settings["tii_sub"] & 0x1F
    else:
        out[59] = 0
    return out


def decode_live(data):
    """The 14-byte live status block (GET s_000000): the board's runtime state."""
    if len(data) < 14:
        raise TransmitterError(f"status block is {len(data)} bytes, expected 14")
    fe = data[4]
    if fe & 0x50:
        rf = "off"
    elif fe == 0x02:
        rf = "active"
    else:
        rf = f"unknown (0x{fe:02X})"
    b9, b10, b11 = data[9], data[10], data[11]
    if b9 in (0x02, 0x04) and b11 == 0x17:
        eti = "connected"
    elif b9 in (0x00, 0x01):
        eti = "off (admin)" if b10 == 0x01 else "off (flash)"
    elif b9 == 0x02 and b11 == 0x14:
        eti = "listening"
    elif b9 == 0x04 and b11 in (0x13, 0x00):
        eti = "connecting"
    else:
        eti = f"unknown (0x{b9:02X}:0x{b10:02X}:0x{b11:02X})"
    flags = data[13]

    def flag(active, happened):
        return "active" if flags & active else ("happened" if flags & happened else "ok")

    return {
        "rf_frontend": rf,
        "eti": eti,
        "broadcasting": bool(flags & 0x40),
        "buffer_pct": round(data[12] * 100 / 255),
        "ifft_overflow": flag(0x01, 0x04),
        "fir_clipped": flag(0x02, 0x08),
    }


# --- the client -------------------------------------------------------------------------

# Boards sit on the local network: never send their requests through a system HTTP proxy.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_locks = {}
_locks_guard = threading.Lock()


def _host_lock(host):
    with _locks_guard:
        return _locks.setdefault(host.lower(), threading.Lock())


class Client:
    def __init__(self, host, username=DEFAULT_USERNAME, password=DEFAULT_PASSWORD, timeout=TIMEOUT):
        self.host = host
        self.base = f"http://{host}"
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.auth = f"Basic {token}"
        self.timeout = timeout

    def _request(self, path, data=None, retries=3, delay=0.5, timeout=None, retry_timeouts=True):
        """One request, retried when the board refuses the connection (its stack takes one at a
        time). A timeout is retried only if retry_timeouts: a board that is busy writing flash
        must not be sent the same step again."""
        last = None
        headers = {"Authorization": self.auth}
        if data is not None:
            headers["Content-Type"] = "application/octet-stream"
        for attempt in range(1, retries + 1):
            req = urllib.request.Request(f"{self.base}/{path}", data=data,
                                         method="POST" if data is not None else "GET", headers=headers)
            try:
                with _opener.open(req, timeout=timeout or self.timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise TransmitterError("login refused: check the username and password") from e
                last = e
            except (urllib.error.URLError, OSError) as e:
                last = e
                if not retry_timeouts and _is_timeout(e):
                    break
            if attempt < retries:
                time.sleep(delay * attempt)
        reason = getattr(last, "reason", last)
        raise TransmitterError(f"{path}: {reason}")

    def read_config(self, retries=3, timeout=None):
        data = self._request(f"b_{SECTOR}", retries=retries, timeout=timeout)
        if len(data) < CFG_LEN:
            raise TransmitterError(f"settings block is {len(data)} bytes, expected {CFG_LEN}")
        return bytearray(data[:CFG_LEN])

    def status(self):
        with _host_lock(self.host):
            cfg = self.read_config(retries=2)
            live = self._request("s_000000", retries=2)
        return {**decode_config(cfg), **decode_live(live)}

    def _erase_and_write(self, new):
        """Erase the settings sector and write new into it; True if reading it back gives new."""
        self._request(f"e_{SECTOR}", timeout=WRITE_TIMEOUT, retry_timeouts=False)
        try:
            self._request(f"_{SECTOR}", data=bytes(new), timeout=WRITE_TIMEOUT, retry_timeouts=False)
        except TransmitterError:
            pass            # it may have landed all the same: the read-back says
        time.sleep(0.5)
        try:
            return self.read_config(retries=5, timeout=WRITE_TIMEOUT) == new
        except TransmitterError:
            return False

    def write(self, settings, hz, source=None):
        """Write the settings, frequency and ETI source (ip, port), check them by reading back,
        then reboot the board.
        Returns False if the board already had them (nothing written, no reboot).

        The board runs on the settings it loaded at boot, so until it reboots a failed write
        doesn't take it off air; it is only rebooted once the read-back matches. A copy of what
        was there before is kept in BACKUP_DIR."""
        with _host_lock(self.host):
            cfg = self.read_config()
            if looks_blank(cfg):
                raise TransmitterError("its settings sector is blank or unreadable, so ODCC won't write onto it "
                                       "(the other settings in it, like the ETI source, would be lost). Restore "
                                       "them on the transmitter's own web page first")
            new = apply_settings(cfg, settings, hz, source)
            if new == cfg:
                return False
            _backup(self.host, cfg)
            # The board's own page does this status call before writing; its failure doesn't matter.
            try:
                self._request("s_010000", retries=1)
            except TransmitterError:
                pass
            if not self._erase_and_write(new) and not self._erase_and_write(new):
                raise TransmitterError(
                    "the settings could not be written and checked, twice. The transmitter was NOT restarted "
                    "and still runs on its old settings, but its stored settings may be blank: don't restart "
                    "or power-cycle it until a write succeeds (try Save and apply again)")
            time.sleep(0.3)
            try:
                self._request("r_000000", retries=5, delay=1.0)
            except TransmitterError:
                pass    # it may drop the connection as it reboots: the next status read tells
        return True


def _is_timeout(e):
    reason = getattr(e, "reason", e)
    return isinstance(reason, TimeoutError) or "timed out" in str(reason)


def looks_blank(cfg):
    """An erased sector reads as 0xFF; without a known source-clock byte nothing can be trusted."""
    return all(b == 0xFF for b in cfg) or cfg[53] not in SRC_FREQ_BY_BYTE53


def _backup(host, cfg):
    """Keep the board's settings from before a write: BACKUP_DIR/<host>.bin (best effort)."""
    if BACKUP_DIR is None:
        return
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        (BACKUP_DIR / (re.sub(r"[^A-Za-z0-9.-]", "_", host) + ".bin")).write_bytes(bytes(cfg))
    except OSError:
        pass


# --- status cache -----------------------------------------------------------------------

_cache = {}
_cache_guard = threading.Lock()


def _client(tx):
    return Client(tx["host"], tx.get("username") or DEFAULT_USERNAME, tx.get("password") or DEFAULT_PASSWORD)


def read_status(tx, fresh=False):
    """{"ok": True, "at", ...status} or {"ok": False, "at", "error"}; reused for STATUS_TTL s."""
    key = (tx["host"].lower(), tx.get("username"), tx.get("password"))
    now = time.time()
    with _cache_guard:
        hit = _cache.get(key)
    if hit and not fresh and now - hit["at"] < STATUS_TTL:
        return hit
    try:
        result = {"ok": True, "at": now, **_client(tx).status()}
    except TransmitterError as e:
        result = {"ok": False, "at": now, "error": str(e)}
    with _cache_guard:
        _cache[key] = result
    return result


def forget_status(tx):
    with _cache_guard:
        _cache.pop((tx["host"].lower(), tx.get("username"), tx.get("password")), None)


def read_statuses(txs):
    """{id: status} for several transmitters, read in parallel (one at a time per host)."""
    txs = list(txs)
    if not txs:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(txs))) as pool:
        results = list(pool.map(read_status, txs))
    return {tx["id"]: r for tx, r in zip(txs, results)}


def write_many(txs, hz, port=None, server_ip=None):
    """Write hz and the ETI source (this server, port), with each transmitter's own saved
    settings, to several boards in parallel.
    {id: True (written, rebooting) | False (already had it) | "error text"}."""
    txs = list(txs)

    def one(tx):
        try:
            return _client(tx).write(tx.get("settings"), hz, source_for(tx, port, server_ip))
        except TransmitterError as e:
            return str(e)
        finally:
            forget_status(tx)

    if not txs:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(txs))) as pool:
        return {tx["id"]: r for tx, r in zip(txs, pool.map(one, txs))}


# --- project ----------------------------------------------------------------------------

def transmitters(project):
    return project.setdefault("transmitters", [])


def find(project, tx_id):
    return next((t for t in transmitters(project) if t.get("id") == tx_id), None)


def of_mux(project, mux):
    return [t for t in transmitters(project) if t.get("mux") == mux.get("id")]


def new_id(project):
    used = {t.get("id") for t in transmitters(project)}
    n = 1
    while f"tx{n}" in used:
        n += 1
    return f"tx{n}"


def host_error(host):
    host = (host or "").strip()
    if not host:
        return "give the transmitter's DNS name or IP address"
    if "/" in host or "@" in host:
        return "give only the DNS name or IP address, without http:// or a path"
    name, _, port = host.rpartition(":") if host.count(":") == 1 else (host, "", "")
    if port and not (port.isdigit() and 0 < int(port) < 65536):
        return f"'{port}' is not a port number"
    try:
        ipaddress.ip_address(name.strip("[]"))
        return None
    except ValueError:
        pass
    return None if _HOST_RE.match(name) else f"'{host}' is not a DNS name or IP address"


def normalize_settings(raw):
    """A clean settings dict from form values. Raises ValueError naming the field."""
    out = {"tii_enabled": bool(raw.get("tii_enabled"))}
    names = {"tii_main": "TII Main Id", "tii_sub": "TII Sub Id", "amplitude": "transmit power",
             "dac_current": "DAC current"}
    for key, (lo, hi) in SETTING_LIMITS.items():
        try:
            value = int(str(raw.get(key)).strip())
        except (TypeError, ValueError):
            raise ValueError(f"{names[key]} must be a whole number")
        if not lo <= value <= hi:
            raise ValueError(f"{names[key]} must be {lo} to {hi}")
        out[key] = value
    return out


def settings_from_status(status):
    """Settings matching what a board has now, to start the form from."""
    return {k: status[k] for k in ("tii_enabled", "tii_main", "tii_sub", "amplitude", "dac_current")}


def split_host(host):
    """(name or address, port or None) from "host", "host:port", "[v6]" or "[v6]:port"."""
    host = host.strip()
    if host.startswith("["):
        name, _, rest = host[1:].partition("]")
        return name, int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else None
    if host.count(":") == 1:
        name, _, port = host.partition(":")
        return name, int(port) if port.isdigit() else None
    return host, None


def server_ip_toward(host):
    """This server's IPv4 address on the route to a board: what the board must connect to.
    A UDP connect sends nothing; it only picks the route."""
    name, _ = split_host(host)
    try:
        addr = socket.getaddrinfo(name, 80, socket.AF_INET, socket.SOCK_DGRAM)[0][4][0]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((addr, 80))
            return sock.getsockname()[0]
    except OSError as e:
        raise TransmitterError(f"can't work out this server's address towards {host}: {e}") from e


def source_for(tx, port, server_ip=None):
    """(ip, port) the board should take its ETI from, or None to leave it as it is."""
    if port is None:
        return None
    return (server_ip or server_ip_toward(tx["host"]), port)


def server_ip_setting(project):
    """The fixed ODCC server address for transmitters, or None for automatic."""
    return (project.get("transmission") or {}).get("server_ip") or None


def mux_eti_port(mux):
    """The ensemble's ZMQ output port, which its transmitters connect to. Raises
    TransmitterError if the ensemble has no ZMQ output."""
    if not zmq_output_enabled(mux):
        raise TransmitterError(f"{mux.get('label')} has its ZMQ output switched off, which is what the "
                               "transmitters read: switch it on first")
    port = mux_ports(mux).get("output")
    if not str(port).isdigit():
        raise TransmitterError(f"{mux.get('label')} has no ZMQ output port")
    return int(port)


def expected_source(project, tx, mux):
    """"ip:port" the board should be on, for showing beside its live value; None if unknown."""
    try:
        ip = server_ip_setting(project) or server_ip_toward(tx["host"])
        return f"{ip}:{mux_eti_port(mux)}"
    except TransmitterError:
        return None


def mux_frequency_hz(mux):
    """The ensemble's channel as a frequency in Hz, or None."""
    block = str(mux.get("channel") or "").strip().upper()
    if block in DAB_BLOCKS:
        return DAB_BLOCKS[block]
    try:
        return round(float(mux.get("frequency_mhz")) * 1e6)
    except (TypeError, ValueError):
        return None


def tii_clashes(project, mux):
    """Readable lines for transmitters of one ensemble that would send the same TII."""
    seen = {}
    lines = []
    for t in of_mux(project, mux):
        s = t.get("settings")
        if not s or not s.get("tii_enabled"):
            continue
        key = (s["tii_main"], s["tii_sub"])
        if key in seen:
            lines.append(f"{t['name']} and {seen[key]} both send TII {key[0]}/{key[1]}: "
                         "in a single-frequency network each transmitter needs its own Sub Id.")
        else:
            seen[key] = t["name"]
    return lines
