from .ensembles import edi_output_enabled, edi_settings, eti_tcp_port, mux_ports, zmq_output_enabled
from .project import service_number
from .protection import mux_type, normalize_broadcast_mode, service_profile  # noqa: F401 (re-exported)


def _clean_key(index: int, svc=None) -> str:
    """Block name: radioN from the service's permanent number, else from its position."""
    return f"radio{service_number(svc or {}) or index}"


def _edi_output(edi):
    """The outputs.edi block: a TCP server EDI receivers connect to, and/or UDP to one address."""
    destinations = []
    if edi["tcp_port"] is not None:
        destinations += [
            "            edi_tcp {",
            "                protocol tcp",
            f"                listenport {edi['tcp_port']}",
            "            }",
        ]
    if edi["udp_destination"] is not None and edi["udp_port"] is not None:
        destinations += [
            "            edi_udp {",
            "                protocol udp",
            f'                destination "{edi["udp_destination"]}"',
            f"                port {edi['udp_port']}",
            "            }",
        ]
    if not destinations:
        return []
    return ["    edi {", "        destinations {", *destinations, "        }", "    }"]


def generate_dabmux(mux):
    """
    Generate a complete working ODR-DabMux 5.1 configuration.

    This generator follows the known-working structure:
    general -> remotecontrol -> ensemble -> services -> subchannels -> components -> outputs
    """
    services = mux.get("services", [])
    ports = mux_ports(mux)

    sfn = bool(mux.get("sfn", True))
    tist_value = "true" if sfn else "false"
    tist_offset = mux.get("tist_offset", 0)

    ensemble_id = mux.get("ensemble_id", "0x8037")
    ecc = mux.get("ecc", "0xE3")
    label = mux.get("label", "DAB Ensemble")
    shortlabel = mux.get("shortlabel", "DAB Ens")[:8]
    international_table = mux.get("international_table", 1)
    local_time_offset = mux.get("local_time_offset", "auto")

    lines = [
        "general {",
        "    dabmode 1",
        "    nbframes 0",
        "    syslog false",
        f"    tist {tist_value}",
        f"    tist_offset {tist_offset}",
        f"    managementport {ports['management']}",
        "    new_fig_carousel false",
        "}",
        "",
        "remotecontrol {",
        f"    telnetport {ports['telnet']}",
        f'    zmqendpoint "tcp://*:{ports["zmq_remote"]}"',
        "}",
        "",
        "ensemble {",
        f"    id {ensemble_id}",
        f"    ecc {ecc}",
        f'    label "{label}"',
        f'    shortlabel "{shortlabel}"',
        f"    international-table {international_table}",
        f"    local-time-offset {local_time_offset}",
        "}",
        "",
        "services {",
    ]

    for idx, svc in enumerate(services, start=1):
        key = _clean_key(idx, svc)
        name = svc.get("name", f"Radio {idx}")
        short = svc.get("shortlabel", name[:8])[:8]
        sid = svc.get("service_id", hex(0x8030 + idx))
        pty = svc.get("pty", 10)
        language = svc.get("language", 29)

        lines += [
            f"    srv_{key} {{",
            f'        label "{name}"',
            f'        shortlabel "{short}"',
            f"        id {sid}",
            f"        pty {pty}",
            f"        language {language}",
            "    }",
        ]

    lines += [
        "}",
        "",
        "subchannels {",
    ]

    for idx, svc in enumerate(services, start=1):
        key = _clean_key(idx, svc)
        bitrate = int(svc.get("bitrate", 96))
        protection = int(svc.get("protection", 3))
        port = int(svc.get("zmq_port", 9000 + idx))
        broadcast_mode = normalize_broadcast_mode(svc)
        profile = service_profile(svc)

        lines += [
            f"    sub_{key} {{",
            f"        type {mux_type(broadcast_mode)}",
            f'        inputfile "tcp://*:{port}"',
            "        zmq-buffer 96",
            "        zmq-prebuffering 48",
            f"        bitrate {bitrate}",
            f"        id {idx}",
            f"        protection-profile {profile}",
            f"        protection {protection}",
            "    }",
        ]

    lines += [
        "}",
        "",
        "components {",
    ]

    for idx, svc in enumerate(services, start=1):
        key = _clean_key(idx, svc)
        lines += [
            f"    comp_{key} {{",
            f"        service srv_{key}",
            f"        subchannel sub_{key}",
            "        figtype 0x2",
            "    }",
        ]

    lines += ["}", "", "outputs {"]
    if zmq_output_enabled(mux):
        if mux.get("zmq_metadata"):
            # Block form: the ZMQ output also carries metadata (e.g. timestamps for ODR-DabMod).
            lines += [
                "    zeromq {",
                f'        endpoint "tcp://*:{ports["output"]}"',
                "        allowmetadata true",
                "    }",
            ]
        else:
            lines.append(f'    zmq "zmq+tcp://*:{ports["output"]}"')
    eti_port = eti_tcp_port(mux)
    if eti_port:
        lines.append(f'    tcp "tcp://*:{eti_port}"')  # raw ETI over a TCP server socket
    if edi_output_enabled(mux):
        lines += _edi_output(edi_settings(mux))
    lines += ['    throttle "simul://"', "}", ""]

    return "\n".join(lines)
