"""Data for the Visuals page: one ensemble's capacity now, and over the next 24 hours.

* Now (the pie chart): what each sub-channel takes in the running mux. With runtime
  reconfiguration (ODR-DynamicDabMux) the sizes change at runtime and the mux can't report
  them, so they come from odcc-scheduler's tracking in scheduler-state.json, as long as it is
  fresh; otherwise from the schedule. Without it, every sub-channel has its configured size.
* Next 24 hours (the stacked area chart): each sub-channel's size over time, from the same
  rules the capacity check uses (reconfig._timeline): bitrate slots, and 0 CU while a service
  with "drop from the ensemble while off air" ticked is off air (ODR-DynamicDabMux takes its
  sub-channel out). A service that is off air without it keeps its full size: its sub-channel
  stays in the mux, input disabled.

Colours: each primary service takes the next slot of a fixed categorical palette, in ensemble
order, and its secondary components a lighter tone of the same hue. The palette is the dark
categorical set of the data-viz reference palette, checked on the ODCC panel surface (#11181e)
with its validator in the order the charts put them side by side (primary, its tint, the next
primary ..., then the white free slice): adjacent pairs are at least 17 delta E apart for normal
vision and 11.5 under protanopia/deuteranopia simulation. A palette slot is never generated: a
9th primary service reuses slot 1 with a 45 degree hatch, a 17th with a 135 degree hatch, and a
second or third secondary component of one service also takes a hatch, so no two neighbours
differ only by a near-identical colour.
"""
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

from .capacity import TOTAL_CU, service_cu
from .components import component_order
from .dabmux import subchannel_name
from .ensembles import mux_name
from .project import service_number
from .reconfig import (
    Size, _timeline, audio_size, describe_size, dropped_at, drops, reconfig_enabled, size_at, size_cu,
)
from .protection import service_profile
from .schedule import is_on_air, is_scheduled, windows

STATE = Path("/home/odr/opendab-control-center/config/scheduler-state.json")
STATE_FRESH = 60          # seconds: older scheduler state isn't taken as the live sizes
HOURS = 24

# Dark categorical slots 1-8, and the lighter tone of each (OKLCH lightness +0.18, chroma x0.9).
PRIMARY = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
SECONDARY = ["#99c7fe", "#ffb89a", "#70e0c1", "#ffcd89", "#fea7c3", "#70e571", "#d0cbff", "#ffb9b5"]
FREE = "#ffffff"
PATTERNS = (None, "hatch45", "hatch135")


def colours(mux):
    """{id(service): {"color", "pattern"}} for every service of the ensemble that is broadcast."""
    out = {}
    primary_index = -1
    k = 0
    pattern_of_primary = 0
    for service, primary in component_order(mux.get("services") or []):
        if primary is None:
            primary_index += 1
            k = 0
            slot = primary_index % len(PRIMARY)
            pattern_of_primary = (primary_index // len(PRIMARY)) % len(PATTERNS)
            out[id(service)] = {"color": PRIMARY[slot], "pattern": PATTERNS[pattern_of_primary]}
        else:
            slot = primary_index % len(PRIMARY)
            out[id(service)] = {"color": SECONDARY[slot],
                                "pattern": PATTERNS[(pattern_of_primary + k) % len(PATTERNS)]}
            k += 1
    return out


def _scheduler_state(now_ts=None):
    """scheduler-state.json if odcc-scheduler wrote it in the last STATE_FRESH seconds, else {}."""
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}
    if (now_ts or time.time()) - int(state.get("updated") or 0) > STATE_FRESH:
        return {}
    return state


def _tracked_size(state, mux, service):
    try:
        b, p, l = state["reconfig"][mux_name(mux)]["sizes"][subchannel_name(service)]
        return Size(int(b), str(p), int(l))
    except (KeyError, TypeError, ValueError):
        return None


def _configured_size(service):
    return Size(int(service.get("bitrate", 0) or 0), service_profile(service),
                int(service.get("protection", 3) or 3))


def _iso(t):
    return t.isoformat(timespec="minutes")


def visuals(mux, now=None, state=None):
    """Everything the Visuals page draws, for one ensemble. JSON-ready."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    end = now + timedelta(hours=HOURS)
    dynamic = reconfig_enabled(mux)
    state = _scheduler_state() if state is None else state
    tracked = bool(dynamic and state.get("reconfig", {}).get(mux_name(mux)))
    cols = colours(mux)

    rows = []
    for service, primary in component_order(mux.get("services") or []):
        number = service_number(service)
        on_air = is_on_air(service, now)

        live_dropped = False
        if dynamic:
            reported = (state.get("services") or {}).get(str(number), {}) if tracked else {}
            live_dropped = (bool(reported["dropped"]) if reported.get("dropped") is not None
                            else dropped_at(mux, service, now))
            if live_dropped:
                size = None                 # out of the ensemble: no CU
            else:
                size = ((_tracked_size(state, mux, service) if tracked else None)
                        or size_at(mux, service, now) or audio_size(service, now))
            timeline = _timeline(mux, service, now, end)
        else:
            size = _configured_size(service)
            timeline = [(now, service_cu(service))]
        cu = size_cu(size) if dynamic else service_cu(service)

        if on_air and live_dropped:
            status = "on air, being restored to the ensemble"
        elif on_air:
            status = "on air"
        elif live_dropped:
            status = "off air, dropped from the ensemble"
        else:
            status = "off air, still in the ensemble (silent)"

        rows.append({
            "number": number,
            "name": service.get("name") or f"Radio {number}",
            "secondary": primary is not None,
            "primary": primary.get("name") if primary is not None else None,
            **cols[id(service)],
            "now": {"cu": cu, "size": describe_size(size) if size else "dropped", "status": status,
                    "on_air": on_air, "dropped": bool(live_dropped)},
            "timeline": [[_iso(t), c] for t, c in timeline],
            "on_air": [[_iso(s), _iso(e)] for s, e in windows(service, now, end)],
            "scheduled": is_scheduled(service),
            "drops": bool(dynamic and drops(mux, service)),
        })

    used = sum(r["now"]["cu"] for r in rows)
    return {
        "ensemble": mux.get("label") or mux_name(mux),
        "mux": mux.get("id"),
        "now": _iso(now),
        "end": _iso(end),
        "total": TOTAL_CU,
        "used": used,
        "free": max(0, TOTAL_CU - used),
        "over": used > TOTAL_CU,
        "free_color": FREE,
        "dynamic": dynamic,
        # Where the sizes "now" come from: the scheduler's tracking of the running mux, the
        # schedule (runtime reconfiguration on, but no fresh tracking), or the configuration.
        "source": "scheduler" if tracked else ("schedule" if dynamic else "config"),
        "services": rows,
    }
