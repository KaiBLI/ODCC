"""Secondary service components.

A secondary component is stored as an entry in an ensemble's "services" list with
"primary": <permanent number of its primary service>. It has its own label (sent as FIG 1/4),
subchannel, input port and encoder, like any service, but no service ID, PTY or language of
its own: radios list it under the primary service, which carries those.

In dabmux.conf it is a component of the primary's srv_ block, placed after the primary's
own component: ODR-DabMux numbers a service's components in order (SCIdS 0 = primary).
"""
from .project import service_number
from .schedule import schedule_error

LABEL_MAX = 16
SHORTLABEL_MAX = 8


def primary_number(service):
    """The primary's permanent number if this is a secondary component, else None."""
    try:
        n = int(service.get("primary"))
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def is_secondary(service):
    return primary_number(service) is not None


def primaries(services):
    return [s for s in services if not is_secondary(s)]


def find_primary(services, service):
    """The primary service entry of a secondary component, or None if it is missing."""
    n = primary_number(service)
    if n is None:
        return None
    for s in services:
        if service_number(s) == n and not is_secondary(s):
            return s
    return None


def secondaries_of(services, primary):
    n = service_number(primary)
    return [s for s in services if n is not None and primary_number(s) == n]


def component_order(services):
    """[(service, primary or None)]: each primary followed by its secondary components.

    Secondary components whose primary is missing are left out: they can't be broadcast.
    """
    out = []
    for p in primaries(services):
        out.append((p, None))
        out += [(s, p) for s in secondaries_of(services, p)]
    return out


def insert_position(services, primary):
    """Index after the primary and its existing secondary components, for a new one."""
    pos = services.index(primary)
    while pos + 1 < len(services) and primary_number(services[pos + 1]) == service_number(primary):
        pos += 1
    return pos + 1


def component_errors(mux):
    """Problems with an ensemble's secondary components and schedules, as readable lines."""
    errors = []
    services = mux.get("services") or []
    for pos, s in enumerate(services, 1):
        name = s.get("name") or "unnamed"
        secondary = is_secondary(s)
        where = f"{'secondary component' if secondary else 'service'} {pos} ({name})"
        error = schedule_error(s)
        if error:
            errors.append(f"{where}: {error}.")
        if not secondary:
            continue
        if primary_number(s) == service_number(s):
            errors.append(f"{where}: cannot be a secondary component of itself.")
        elif find_primary(services, s) is None:
            errors.append(f"{where}: its primary service (number {primary_number(s)}) is not a "
                          "primary service in this ensemble.")
        if secondaries_of(services, s):
            errors.append(f"{where}: has secondary components of its own; only a primary service can.")
        if not str(s.get("name") or "").strip():
            errors.append(f"{where}: needs a label; radios show it as the component's name.")
    return errors
