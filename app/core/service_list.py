"""The rows of the service tables (dashboard and Service Manager).

Services are listed with each secondary component directly under its primary, and numbered
by primary service: the 8th primary service is "8", or "8.1" once it has secondary
components, which are "8.2", "8.3" and so on. A secondary whose primary is missing is listed
last, as "?".

The number is only for display. Each row keeps the service's position in the ensemble's
service list (`pos0`, from 0), which the edit, delete and encoder pages and the audio level
API are keyed by.
"""
from .capacity import service_cu
from .components import find_primary, is_secondary, primaries, secondaries_of
from .languages import LANGUAGES
from .protection import DAB, normalize_broadcast_mode, protection_label

# EN 300 401 / TS 101 756 table 12, as on the service form.
PTY_NAMES = {
    0: "No programme type", 1: "News", 2: "Current Affairs", 3: "Information", 4: "Sport",
    5: "Education", 6: "Drama", 7: "Culture", 8: "Science", 9: "Varied", 10: "Pop Music",
    11: "Rock Music", 12: "Easy Listening Music", 13: "Light Classical", 14: "Serious Classical",
    15: "Other Music", 16: "Weather/Meteorology", 17: "Finance/Business",
    18: "Children's programmes", 19: "Social Affairs", 20: "Religion", 21: "Phone In",
    22: "Travel", 23: "Leisure", 24: "Jazz Music", 25: "Country Music", 26: "National Music",
    27: "Oldies Music", 28: "Folk Music", 29: "Documentary", 30: "Not used", 31: "Not used",
}
LANGUAGE_NAMES = dict(LANGUAGES)


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _row(service, pos0, label, primary):
    secondary = primary is not None or is_secondary(service)
    pty = None if secondary else _int(service.get("pty", 10))
    language = None if secondary else _int(service.get("language", 9))
    return {
        "service": service,
        "pos0": pos0,
        "pos": pos0 + 1,
        "label": label,
        "secondary": secondary,
        "primary": primary,
        "mode": "DAB" if normalize_broadcast_mode(service) == DAB else "DAB+",
        "protection": protection_label(service),
        "cu": service_cu(service),
        "pty": pty,
        "pty_name": PTY_NAMES.get(pty, "Unknown") if pty is not None else "",
        "language": language,
        "language_name": LANGUAGE_NAMES.get(language, "Unknown") if language is not None else "",
    }


def service_rows(mux):
    """The table rows, in display order (see the module docstring)."""
    services = list((mux or {}).get("services") or [])
    position = {id(s): k for k, s in enumerate(services)}
    rows, listed = [], set()
    for n, p in enumerate(primaries(services), 1):
        subs = secondaries_of(services, p)
        rows.append(_row(p, position[id(p)], f"{n}.1" if subs else str(n), None))
        listed.add(id(p))
        for j, s in enumerate(subs, 2):
            rows.append(_row(s, position[id(s)], f"{n}.{j}", p))
            listed.add(id(s))
    for s in services:                       # secondaries without their primary
        if id(s) not in listed:
            rows.append(_row(s, position[id(s)], "?", find_primary(services, s)))
    return rows
