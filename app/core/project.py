import json
import os
import tempfile
from pathlib import Path

from .ensembles import DEFAULT_PORTS, slugify, suggest_ports

DEFAULT_PROJECT = {
    "name": "OpenDAB Control Center",
    "version": "0.30",
    "multiplexes": [{
        "id": "opendab",
        "ports": {"management": 12720, "telnet": 12721, "zmq_remote": 12722, "output": 9088},
        "label": "OpenDAB",
        "shortlabel": "OPENDAB",
        "channel": "7B",
        "ensemble_id": "0x8040",
        "ecc": "0xE3",
        "international_table": 1,
        "local_time_offset": "auto",
        "services": []
    }]
}

# Every service has a permanent number N, unique across all ensembles and never reused.
# Everything on the host named after a service uses it: radioN (PAD folder, stats and PAD
# sockets, audio gain), odcc-audioenc-radioN and odcc-padenc-radioN. Deleting or moving a
# service therefore never renames another one, and a new service never inherits a deleted
# service's metadata, logo or gain.


def service_number(service):
    """The service's permanent number, or None if it has none (yet)."""
    try:
        n = int(service.get("number"))
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def service_key(service):
    return f"radio{service_number(service)}"


def migrate_project(project):
    """Give every ensemble an id and every service a permanent number. Returns True if anything changed.

    Deterministic, so a daemon that only migrates in memory agrees with the web app, which saves it.
    On the first migration the first ensemble's services keep their old positional names
    (service 1 is radio1, ...), so an existing install sees no change on disk or in supervisor.
    """
    changed = False
    muxes = project.get("multiplexes") or []

    # An ensemble's id is its config name: dabmux-<id>.conf, program odr-dabmux-<id>.
    used_ids = set()
    for k, mux in enumerate(muxes):
        mux_id = str(mux.get("id") or "").strip()
        before_ports = "ports" not in mux
        if not mux_id or mux_id in used_ids or (before_ports and mux_id == "default"):
            # "default" was a placeholder: name the ensemble after its label instead.
            base = slugify(mux.get("label"), f"ensemble{k + 1}")
            mux_id, n = base, 2
            while mux_id in used_ids:
                mux_id = f"{base[:29]}-{n}"
                n += 1
            mux["id"] = mux_id
            changed = True
        used_ids.add(mux_id)

    # Projects from before per-ensemble ports: the first ensemble keeps the ports ODCC
    # always used, so listeners don't need changing; any other gets free ones.
    for k, mux in enumerate(muxes):
        if "ports" not in mux:
            mux["ports"] = dict(DEFAULT_PORTS) if k == 0 else suggest_ports(project)
            changed = True

    legacy = "next_service_number" not in project
    seen, missing = set(), []
    for k, mux in enumerate(muxes):
        for pos, service in enumerate(mux.get("services") or [], 1):
            n = service_number(service)
            if n is None or n in seen:
                missing.append((k, pos, service))
            else:
                seen.add(n)

    try:
        next_n = int(project.get("next_service_number") or 1)
    except (TypeError, ValueError):
        next_n = 1
    next_n = max(next_n, 1)

    if legacy:
        # Keep radioN = position for the first ensemble while that number is free.
        for item in list(missing):
            k, pos, service = item
            if k == 0 and pos not in seen:
                service["number"] = pos
                seen.add(pos)
                missing.remove(item)
                changed = True

    next_n = max(next_n, max(seen, default=0) + 1)
    for _, _, service in missing:
        service["number"] = next_n
        seen.add(next_n)
        next_n += 1
        changed = True

    if project.get("next_service_number") != next_n:
        project["next_service_number"] = next_n
        changed = True
    return changed


def new_service_number(project):
    """Reserve a number for a new service. The caller saves the project."""
    migrate_project(project)
    n = project["next_service_number"]
    project["next_service_number"] = n + 1
    return n


def all_services(project):
    """(ensemble index, 1-based position in the ensemble, service) for every service, in order."""
    for k, mux in enumerate(project.get("multiplexes") or []):
        for pos, service in enumerate(mux.get("services") or [], 1):
            yield k, pos, service


def number_at(project, position, mux_index=0):
    """Permanent number of the service at a 1-based position in an ensemble, or None."""
    try:
        services = project["multiplexes"][mux_index].get("services") or []
    except (IndexError, KeyError, TypeError):
        return None
    if 1 <= position <= len(services):
        return service_number(services[position - 1])
    return None


def read_project(path: Path):
    """The project, migrated in memory only. For daemons: the web app is what saves the migration."""
    project = json.loads(Path(path).read_text())
    migrate_project(project)
    return project


def load_project(path: Path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        save_project(path, DEFAULT_PROJECT)
    project = json.loads(path.read_text())
    if migrate_project(project):
        try:
            save_project(path, project)
        except OSError:
            pass  # A reader without write access still gets the migrated project.
    return project

def save_project(path: Path, data):
    """Atomic project save in the same directory; avoids EXDEV and partial writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=4, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent)
    )
    tmp = Path(tmp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, 0o664)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass

def save_text(path: Path, text: str, mode=0o664):
    """Atomic text save in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent)
    )
    tmp = Path(tmp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
