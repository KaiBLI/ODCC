"""One ODR-DabMux per ensemble: its config name, config file, supervisor program and ports.

Each ensemble's "id" is its config name. It names everything the ensemble has on the host:
/home/odr/config/dabmux-<id>.conf and the supervisor program odr-dabmux-<id>. The ports each
ODR-DabMux listens on are set per ensemble and must not clash with anything else on the host.
"""
import re
from pathlib import Path

CONFIG_DIR = Path("/home/odr/config")
LEGACY_CONF = CONFIG_DIR / "dabmux.conf"
LEGACY_PROGRAM = "odr-dabmux"
SUPERVISOR_CONF = Path("/etc/supervisor/conf.d/odcc-dabmux.conf")
LEGACY_SUPERVISOR_CONF = Path("/etc/supervisor/conf.d/odr-dabmux.conf")
LOG_DIR = Path("/home/odr/logs")

# (key in mux["ports"], label, the single-ensemble port ODCC always used)
PORT_FIELDS = (
    ("management", "Management port", 12720),
    ("telnet", "Telnet remote control port", 12721),
    ("zmq_remote", "ZMQ remote control port", 12722),
    ("output", "ZMQ output port", 9088),
)
DEFAULT_PORTS = {key: port for key, _, port in PORT_FIELDS}
PORT_LABELS = {key: label for key, label, _ in PORT_FIELDS}

# Other ODCC listeners on this host.
RESERVED_PORTS = {8090: "the ODCC web interface", 8091: "the PAD manager", 8092: "the PAD helper",
                  5991: "the EDInbark stream server (Listen on Now Playing)"}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
NAME_RULE = "1-32 characters: lower-case letters, digits and '-', not starting with '-'"


def slugify(text, fallback="ensemble"):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:32].strip("-")
    return slug or fallback


def mux_name(mux):
    return str(mux.get("id") or "")


def conf_path(mux):
    return CONFIG_DIR / f"dabmux-{mux_name(mux)}.conf"


def program_name(mux):
    return f"odr-dabmux-{mux_name(mux)}"


def is_program_name(name):
    """True for an ensemble's supervisor program name (any well-formed one)."""
    return name.startswith("odr-dabmux-") and bool(NAME_RE.match(name[len("odr-dabmux-"):]))


def mux_ports(mux):
    """{port key: value as stored}; a missing key gets the single-ensemble default."""
    stored = mux.get("ports") or {}
    return {key: stored.get(key, DEFAULT_PORTS[key]) for key in DEFAULT_PORTS}


def eti_tcp_port(mux):
    """The optional ETI-over-TCP output port (raw ETI to a TCP client), or None if not set."""
    value = mux.get("eti_tcp_port")
    return None if value in (None, "", 0) else value


def zmq_output_enabled(mux):
    """ZMQ output (what the modulators read). On unless switched off: older projects have no key."""
    return mux.get("zmq_output", True) is not False


def edi_output_enabled(mux):
    return bool(mux.get("edi_output"))


def edi_settings(mux):
    """{"tcp_port", "udp_destination", "udp_port"}: a missing or empty value is None."""
    edi = mux.get("edi") or {}
    return {key: (None if edi.get(key) in (None, "", 0) else edi.get(key))
            for key in ("tcp_port", "udp_destination", "udp_port")}


def _int_port(value):
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def _owners(project):
    """[(port or None, raw value, description)] for every port an ODR-DabMux on this host listens on."""
    out = []
    muxes = project.get("multiplexes") or []
    for mux in muxes:
        name = mux.get("label") or mux_name(mux)
        for key, value in mux_ports(mux).items():
            if key == "output" and not zmq_output_enabled(mux):
                continue
            out.append((_int_port(value), value, f"{name}: {PORT_LABELS[key].lower()}"))
        eti = eti_tcp_port(mux)
        if eti is not None:
            out.append((_int_port(eti), eti, f"{name}: ETI TCP output port"))
        edi_tcp = edi_settings(mux)["tcp_port"]
        if edi_output_enabled(mux) and edi_tcp is not None:
            out.append((_int_port(edi_tcp), edi_tcp, f"{name}: EDI TCP output port"))
        for pos, service in enumerate(mux.get("services") or [], 1):
            value = service.get("zmq_port", 9000 + pos)
            out.append((_int_port(value), value,
                        f"{name}: input of service {pos} ({service.get('name') or 'unnamed'})"))
    return out


def output_errors(mux):
    """Problems with the ensemble's ZMQ / EDI / ETI outputs (port clashes are checked host-wide)."""
    errors = []
    if edi_output_enabled(mux):
        edi = edi_settings(mux)
        if edi["udp_destination"] is None and edi["udp_port"] is not None:
            errors.append("EDI UDP needs a destination address as well as a port.")
        if edi["udp_destination"] is not None:
            if not re.match(r"^[A-Za-z0-9.:-]+$", str(edi["udp_destination"])):
                errors.append(f"EDI UDP destination '{edi['udp_destination']}' is not a host name or IP address.")
            if edi["udp_port"] is None:
                errors.append("EDI UDP needs a destination port as well as an address.")
            elif _int_port(edi["udp_port"]) is None:
                errors.append(f"EDI UDP port '{edi['udp_port']}' is not a port number (1-65535).")
        if edi["tcp_port"] is None and edi["udp_destination"] is None:
            errors.append("EDI output is on but has no TCP port and no UDP destination.")
    if not zmq_output_enabled(mux) and not edi_output_enabled(mux) and eti_tcp_port(mux) is None:
        errors.append("ZMQ and EDI output are both off and there is no ETI TCP port: the mux would send nothing.")
    return errors


def ensemble_errors(project):
    """Problems that stop the ensembles from running side by side, as readable lines."""
    errors = []
    muxes = project.get("multiplexes") or []
    names, eids = {}, {}
    for k, mux in enumerate(muxes, 1):
        label = mux.get("label") or f"Ensemble {k}"
        name = mux_name(mux)
        if not NAME_RE.match(name):
            errors.append(f"{label}: config name '{name}' is not valid ({NAME_RULE}).")
        elif name in names:
            errors.append(f"{label}: config name '{name}' is already used by {names[name]}.")
        else:
            names[name] = label

        eid = str(mux.get("ensemble_id") or "").strip().lower()
        if eid and eid in eids:
            errors.append(f"{label}: ensemble ID {mux.get('ensemble_id')} is already used by {eids[eid]}.")
        eids.setdefault(eid, label)

        errors += [f"{label}: {e}" for e in output_errors(mux)]

        # Imported here: components imports project, which imports this module.
        from .components import component_errors
        errors += [f"{label}: {e}" for e in component_errors(mux)]
        from .reconfig import reconfig_errors
        errors += [f"{label}: {e}" for e in reconfig_errors(mux)]

        sids = {}
        for pos, service in enumerate(mux.get("services") or [], 1):
            sid = str(service.get("service_id") or "").strip().lower()
            if sid and sid in sids:
                errors.append(f"{label}: service {pos} ({service.get('name') or 'unnamed'}) has service ID "
                              f"{service.get('service_id')}, already used by service {sids[sid]}.")
            sids.setdefault(sid, pos)

    seen = {}
    for port, value, owner in _owners(project):
        if port is None:
            errors.append(f"{owner}: '{value}' is not a port number (1-65535).")
        elif port in RESERVED_PORTS:
            errors.append(f"{owner}: port {port} is used by {RESERVED_PORTS[port]}.")
        elif port in seen:
            errors.append(f"{owner}: port {port} is already used by {seen[port]}.")
        else:
            seen[port] = owner
    return errors


class EnsembleConfigError(ValueError):
    """Raised instead of writing mux config for ensembles that can't run side by side."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("ensemble config refused: " + "; ".join(self.errors))


def require_valid_ensembles(project):
    errors = ensemble_errors(project)
    if errors:
        raise EnsembleConfigError(errors)


def used_ports(project):
    return {port for port, _, _ in _owners(project) if port is not None} | set(RESERVED_PORTS)


def suggest_ports(project):
    """Free ports for a new ensemble: the defaults moved up in steps of 10 until none is taken."""
    used = used_ports(project)
    step = 0
    while True:
        ports = {key: port + step for key, port in DEFAULT_PORTS.items()}
        if not used & set(ports.values()):
            return ports
        step += 10


def suggest_input_port(project):
    """First free port from 9001 up for a new service input."""
    used = used_ports(project)
    port = 9001
    while port in used:
        port += 1
    return port


def unique_name(project, wanted):
    taken = {mux_name(m) for m in project.get("multiplexes") or []}
    base = slugify(wanted)
    name, n = base, 2
    while name in taken:
        suffix = f"-{n}"
        name = base[:32 - len(suffix)] + suffix
        n += 1
    return name


def mux_index(project, name):
    """Index of the ensemble with this config name, or None."""
    for k, mux in enumerate(project.get("multiplexes") or []):
        if mux_name(mux) == name:
            return k
    return None


def supervisor_config(project, muxes=None):
    """odcc-dabmux.conf: one odr-dabmux program per ensemble (default: all ensembles)."""
    if muxes is None:
        muxes = project.get("multiplexes") or []
    lines = ["; Auto-generated by OpenDAB Control Center: one ODR-DabMux per ensemble.", ""]
    for mux in muxes:
        name = program_name(mux)
        lines += [
            f"; {mux.get('label') or mux_name(mux)}",
            f"[program:{name}]",
            f"command=/usr/bin/odr-dabmux {conf_path(mux)}",
            "user=odr",
            "autostart=true",
            "autorestart=true",
            f"stdout_logfile={LOG_DIR}/dabmux-{mux_name(mux)}.log",
            f"stderr_logfile={LOG_DIR}/dabmux-{mux_name(mux)}.err",
            "",
        ]
    return "\n".join(lines)
