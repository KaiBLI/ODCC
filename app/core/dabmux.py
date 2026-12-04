def _clean_key(index: int) -> str:
    return f"radio{index}"


def normalize_broadcast_mode(service):
    """Return 'dab' or 'dabplus' for a service, with backwards-compatible inference."""
    value = str(service.get("broadcast_mode") or service.get("transmission_mode") or "").strip().lower()
    if value in ("dab", "mp2", "mpeg", "legacy", "mpeg-layer-2"):
        return "dab"
    if value in ("dabplus", "dab+", "aac", "aacplus", "aac-lc"):
        return "dabplus"

    enc = service.get("encoder") or {}
    codec = str(enc.get("codec") or service.get("codec") or "aacplus").strip().lower().replace("_", "-")
    if codec in ("mp2", "mpeg", "dab", "mpeg-layer-2", "mpeg2"):
        return "dab"
    return "dabplus"


def generate_dabmux(mux):
    """
    Generate a complete working ODR-DabMux 5.1 configuration.

    This generator follows the known-working structure:
    general -> remotecontrol -> ensemble -> services -> subchannels -> components -> outputs
    """
    services = mux.get("services", [])

    sfn = bool(mux.get("sfn", True))
    tist_value = "true" if sfn else "false"
    tist_offset = mux.get("tist_offset", 0)

    ensemble_id = mux.get("ensemble_id", "0x8037")
    ecc = mux.get("ecc", "0xE3")
    label = mux.get("label", "DAB Lokaal 35")
    shortlabel = mux.get("shortlabel", "Lokaal35")[:8]
    international_table = mux.get("international_table", 1)
    local_time_offset = mux.get("local_time_offset", "auto")

    lines = [
        "general {",
        "    dabmode 1",
        "    nbframes 0",
        "    syslog false",
        f"    tist {tist_value}",
        f"    tist_offset {tist_offset}",
        "    managementport 12720",
        "    new_fig_carousel false",
        "}",
        "",
        "remotecontrol {",
        "    telnetport 12721",
        '    zmqendpoint "tcp://*:12722"',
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
        key = _clean_key(idx)
        name = svc.get("name", f"Radio {idx}")
        short = svc.get("shortlabel", name[:8]).replace(" ", "")[:8]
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
        key = _clean_key(idx)
        bitrate = int(svc.get("bitrate", 96))
        protection = int(svc.get("protection", 3))
        port = int(svc.get("zmq_port", 9000 + idx))
        broadcast_mode = normalize_broadcast_mode(svc)

        lines += [
            f"    sub_{key} {{",
            f"        type {broadcast_mode}",
            f'        inputfile "tcp://*:{port}"',
            "        zmq-buffer 96",
            "        zmq-prebuffering 48",
            f"        bitrate {bitrate}",
            f"        id {idx}",
            f"        protection {protection}",
            "    }",
        ]

    lines += [
        "}",
        "",
        "components {",
    ]

    for idx, svc in enumerate(services, start=1):
        key = _clean_key(idx)
        lines += [
            f"    comp_{key} {{",
            f"        service srv_{key}",
            f"        subchannel sub_{key}",
            "        figtype 0x2",
            "    }",
        ]

    lines += [
        "}",
        "",
        "outputs {",
        '    zmq "zmq+tcp://*:9088"',
        '    throttle "simul://"',
        "}",
        "",
    ]

    return "\n".join(lines)
