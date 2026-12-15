"""Scheduled sub-channel resizing with ODR-DynamicDabMux (runtime reconfiguration).

ODR-DynamicDabMux (our fork of ODR-DabMux, branch dynamic-reconfig-experiment) can change a
sub-channel's bitrate and protection while it runs, over the remote control:

    set mux reconfig_stage sub_radio5:64:UEP:3      (one line per sub-channel)
    set mux reconfig_apply announce:220             (or splice)
    get mux reconfig_state                          -> "idle staged=0; last: switched at ..."

It can also drop a service, or a secondary component, from the ensemble at runtime, which takes
its sub-channel out and frees its CU (4779af2 or later):

    set srv_radio5 dropped 1    (a service; comp_radioN for a secondary component)
    set srv_radio5 dropped 0    (restore: refused if it doesn't fit in 864 CU)
    get srv_radio5 dropped      -> "1" / "0", the applied state

Stock ODR-DabMux has none of this, so it is switched on per ensemble ("reconfig": {"enabled":
true, ...}) only where the fork runs.

Two things change a service's size over time:

* bitrate slots: service["reconfig"]["slots"], time slots like the on-air hours (see
  schedule.py) that each carry a bitrate, protection profile and protection level. Outside
  every slot the service uses its normal settings. Where slots overlap, the first one wins.
* drop while off air: service["reconfig"]["off_air"] = True. While a scheduled service is off
  air it is dropped from the ensemble: out of the service list, and its sub-channel out of the
  multiplex, taking no CU. On air it is restored at its normal size, or its bitrate slot's.

A primary service that has secondary components can't be dropped (can_drop()): the mux drops
a service only once all its secondary components are, and the service form greys the box out.
A secondary component is dropped on its own (comp_radioN), from under its primary.

Every service with the box ticked starts dropped (`dropped true` in dabmux.conf), whatever the
time, so the mux always starts: the sub-channels that start in it must fit in 864 CU, not all of
them. odcc-scheduler restores the ones on air within seconds. Its sub-channel keeps its normal
size in dabmux.conf; before restoring it, odcc-scheduler resizes it to its slot's if one is
running (a dropped sub-channel takes no CU, so that always fits). The services on air must fit
in 864 CU at every moment of the schedule; reconfig_errors() checks this and the start.

The encoder of every service in such an ensemble reads its bitrate from a file at each start
(bitrate_file()). odcc-scheduler keeps that file at the size the sub-channel has in the mux
(written once a switch has happened) and restarts a running encoder whose bitrate differs.
"""
from bisect import bisect_right
from collections import namedtuple
from datetime import datetime, timedelta
from pathlib import Path

from .components import is_secondary, secondaries_of
from .project import service_number
from .protection import (
    normalize_broadcast_mode,
    normalize_profile,
    protection_error,
    service_profile,
    subchannel_cu,
)
from .schedule import (
    MAX_EVERY_WEEKS,
    ScheduleError,
    describe_slot,
    describe_time,
    is_on_air,
    is_scheduled,
    normalize_schedule,
    normalize_slot,
    windows,
)

TOTAL_CU = 864
MODES = ("announce", "splice")
DEFAULT_MODE = "announce"
DEFAULT_LEAD_CIFS = 220      # the fork's default: about 5.3 s, plus rounding to 20 CIFs
MAX_LEAD_CIFS = 230          # the fork's limit (switch < 250 CIFs ahead for FIG 0/0)
CIF_SECONDS = 0.024

# Under run/, which install.sh leaves alone (rsync --delete would remove it from config/).
BITRATE_DIR = Path("/home/odr/opendab-control-center/run/encoder-bitrate")


class ReconfigError(ValueError):
    pass


Size = namedtuple("Size", "bitrate profile protection")


def size_cu(size):
    """CU of a sub-channel this size; 0 for None, a dropped sub-channel."""
    if size is None:
        return 0
    return subchannel_cu(size.profile, size.protection, size.bitrate) or 0


def stage_value(subchannel, size):
    """The reconfig_stage value: '<subchannel>:<bitrate>:<EEP_A|EEP_B|UEP>:<level>'."""
    return f"{subchannel}:{size.bitrate}:{size.profile}:{size.protection}"


def describe_size(size):
    if size.profile == "UEP":
        prot = f"UEP {size.protection}"
    else:
        prot = f"EEP {size.protection}-{'B' if size.profile == 'EEP_B' else 'A'}"
    return f"{size.bitrate} kbps {prot}"


# --- ensemble settings ------------------------------------------------------------------

def reconfig_enabled(mux):
    return bool((mux.get("reconfig") or {}).get("enabled"))


def reconfig_settings(mux):
    """{"enabled", "mode", "lead_cifs"} with defaults filled in."""
    raw = mux.get("reconfig") or {}
    mode = str(raw.get("mode") or DEFAULT_MODE).strip().lower()
    try:
        lead = int(raw.get("lead_cifs") or DEFAULT_LEAD_CIFS)
    except (TypeError, ValueError):
        lead = DEFAULT_LEAD_CIFS
    return {"enabled": bool(raw.get("enabled")), "mode": mode, "lead_cifs": lead}


def apply_argument(mux):
    """The reconfig_apply value for this ensemble: 'splice' or 'announce:<lead>'."""
    s = reconfig_settings(mux)
    return "splice" if s["mode"] == "splice" else f"announce:{s['lead_cifs']}"


def switch_timeout(mux):
    """Seconds to wait for a switch before giving up on it."""
    s = reconfig_settings(mux)
    lead = 0 if s["mode"] == "splice" else s["lead_cifs"] + 20
    return lead * CIF_SECONDS + 20


def settings_errors(mux):
    s = reconfig_settings(mux)
    errors = []
    if s["mode"] not in MODES:
        errors.append(f"reconfiguration mode must be announce or splice, not '{s['mode']}'.")
    if not 1 <= s["lead_cifs"] <= MAX_LEAD_CIFS:
        errors.append(f"announce lead must be 1 to {MAX_LEAD_CIFS} CIFs (got {s['lead_cifs']}).")
    return errors


# --- service sizes ----------------------------------------------------------------------

def base_size(service):
    """The service's normal size: its bitrate and protection from the service form."""
    return Size(int(service.get("bitrate", 0) or 0), service_profile(service),
                int(service.get("protection", 3) or 3))


def _size_from(raw, service):
    mode = normalize_broadcast_mode(service)
    try:
        bitrate = int(raw.get("bitrate"))
        level = int(raw.get("protection"))
    except (TypeError, ValueError):
        raise ReconfigError("bitrate and protection level must be numbers")
    profile = normalize_profile(raw.get("protection_profile") or service_profile(service), mode)
    return Size(bitrate, profile, level)


def _size_dict(size):
    return {"bitrate": size.bitrate, "protection_profile": size.profile, "protection": size.protection}


def _audio_error(service, size):
    # Imported here: codec_rules imports protection, as this module does; keep it one-way.
    from .codec_rules import audio_format_error, channel_mode_error, service_channels, service_sample_rate
    mode = normalize_broadcast_mode(service)
    enc = service.get("encoder") or {}
    stereo = enc.get("stereo_mode") or service.get("stereo_mode")
    sr = service_sample_rate(service)
    return (audio_format_error(mode, size.bitrate, sr)
            or channel_mode_error(mode, service_channels(service), stereo, size.bitrate, sr))


def _check_size(service, size):
    mode = normalize_broadcast_mode(service)
    error = protection_error(mode, size.profile, size.protection, size.bitrate) or _audio_error(service, size)
    if error:
        raise ReconfigError(error)


def normalize_reconfig(raw, service):
    """A clean copy of service["reconfig"]. Raises ReconfigError naming the slot that is wrong.

    Sizes are checked against the service's broadcast mode, sample rate and channel mode, so
    validate after the rest of the service form has been applied."""
    raw = raw or {}
    slots = []
    for n, slot in enumerate(raw.get("slots") or [], 1):
        try:
            clean = normalize_slot(slot)
            size = _size_from(slot, service)
            _check_size(service, size)
        except (ScheduleError, ReconfigError) as e:
            raise ReconfigError(f"bitrate slot {n}: {e}")
        clean.update(_size_dict(size))
        slots.append(clean)
    out = {"slots": slots}
    # Older projects stored a chosen size here: any value but false/empty now means "shrink".
    if raw.get("off_air"):
        out["off_air"] = True
    return out


def _clean(service):
    try:
        return normalize_reconfig(service.get("reconfig"), service)
    except ReconfigError:
        return {"slots": []}


def has_slots(service):
    return bool(_clean(service)["slots"])


def drops(mux, service):
    """True if the service (or secondary component) is dropped from the ensemble while off air:
    runtime reconfiguration on, the box ticked, on-air hours (a 24/7 service is never off air),
    and can_drop()."""
    return (reconfig_enabled(mux) and bool(_clean(service).get("off_air"))
            and is_scheduled(service) and can_drop(mux, service))


def dropped_at(mux, service, now=None):
    """True if the service or secondary component should be out of the ensemble now."""
    return drops(mux, service) and not is_on_air(service, now)


def _slot_service(slot):
    """A stand-in service whose on-air hours are this one slot, to reuse schedule.py."""
    return {"schedule": {"always_on": False, "slots": [slot]}}


def active_slot(service, now=None):
    """The first bitrate slot running now, or None."""
    for slot in _clean(service)["slots"]:
        if is_on_air(_slot_service(slot), now):
            return slot
    return None


def audio_size(service, now=None):
    """The size the service's audio uses now: its bitrate slot's, or its normal size."""
    slot = active_slot(service, now)
    return _size_from(slot, service) if slot else base_size(service)


def size_at(mux, service, now=None):
    """The sub-channel size the service should have now; None while it is dropped."""
    if dropped_at(mux, service, now):
        return None
    return audio_size(service, now)


def start_size(mux, service):
    """The size written to dabmux.conf: odcc-scheduler resizes from there. A service that
    drops starts dropped (starts_dropped()) but keeps its normal size, for when it is restored."""
    return base_size(service)


def starts_dropped(mux, service):
    """True if the service starts dropped (`dropped true` in dabmux.conf)."""
    return drops(mux, service)


def size_reason(mux, service, now=None):
    """Why the service has its size now: 'normal', 'dropped while off air' or the slot."""
    if dropped_at(mux, service, now):
        return "dropped while off air"
    slot = active_slot(service, now)
    return describe_slot(slot) if slot else "normal"


def dynamic_bitrate(mux, service):
    """True if the service's encoder takes its bitrate from bitrate_file(): every service of an
    ensemble with runtime reconfiguration on. odcc-scheduler keeps the file at the size its
    sub-channel has in the mux, so the encoder always matches it, also while the sub-channel
    is still at a size the service no longer has (a bitrate slot just deleted, say)."""
    return reconfig_enabled(mux)


def bitrate_file(number):
    return BITRATE_DIR / f"radio{number}"


# --- capacity over time -----------------------------------------------------------------

def _horizon(services):
    longest = 1
    for s in services:
        slots = []
        try:
            slots += normalize_schedule(s.get("schedule"))["slots"]
        except ScheduleError:
            pass
        slots += _clean(s)["slots"]
        longest = max([longest] + [slot["every_weeks"] for slot in slots])
    return timedelta(days=7 * min(longest, MAX_EVERY_WEEKS) + 1)


def _inside(wins, starts, t):
    i = bisect_right(starts, t) - 1
    return i >= 0 and wins[i][0] <= t < wins[i][1]


def _timeline(mux, service, start, end):
    """[(time, CU)] from start: the service's size at start, then at each change. 0 while it
    is dropped."""
    on = windows(service, start, end) if drops(mux, service) else None
    slot_wins = [windows(_slot_service(slot), start, end) for slot in _clean(service)["slots"]]
    sizes = [_size_from(slot, service) for slot in _clean(service)["slots"]]
    edges = {start}
    for wins in ([on] if on else []) + slot_wins:
        for s, e in wins:
            edges.update((s, e))
    on_starts = [s for s, _ in on] if on is not None else None
    slot_starts = [[s for s, _ in w] for w in slot_wins]
    out, last = [], None
    for t in sorted(x for x in edges if start <= x < end):
        if on is not None and not _inside(on, on_starts, t):
            size = None
        else:
            size = next((sz for w, st, sz in zip(slot_wins, slot_starts, sizes) if _inside(w, st, t)),
                        base_size(service))
        cu = size_cu(size)
        if cu != last:
            out.append((t, cu))
            last = cu
    return out


def on_air_timeline(service, start, end, resizing=True):
    """[(time, CU)] from start: what the service carries audio in, 0 while it is off air.

    On air it has its normal size or, with resizing (runtime reconfiguration on), its bitrate
    slot's. Without resizing the slots are never applied, so only the normal size counts."""
    on = windows(service, start, end)
    slots = _clean(service)["slots"] if resizing else []
    slot_wins = [windows(_slot_service(slot), start, end) for slot in slots]
    sizes = [_size_from(slot, service) for slot in slots]
    edges = {start}
    for wins in [on] + slot_wins:
        for s, e in wins:
            edges.update((s, e))
    on_starts = [s for s, _ in on]
    slot_starts = [[s for s, _ in w] for w in slot_wins]
    out, last = [], None
    for t in sorted(x for x in edges if start <= x < end):
        if not _inside(on, on_starts, t):
            cu = 0
        else:
            size = next((sz for w, st, sz in zip(slot_wins, slot_starts, sizes) if _inside(w, st, t)),
                        base_size(service))
            cu = size_cu(size)
        if cu != last:
            out.append((t, cu))
            last = cu
    return out


def _peak(services, timelines):
    """(highest total of the timelines, when it first happens, each service's CU then)."""
    events = []
    for k, timeline in enumerate(timelines):
        for t, cu in timeline:
            events.append((t, k, cu))
    events.sort(key=lambda e: e[0])
    current = [0] * len(services)
    best, best_at, best_sizes = -1, None, []
    i = 0
    while i < len(events):
        t = events[i][0]
        while i < len(events) and events[i][0] == t:
            current[events[i][1]] = events[i][2]
            i += 1
        total = sum(current)
        if total > best:
            best, best_at, best_sizes = total, t, list(current)
    return max(best, 0), best_at, best_sizes


def peak_allocated(mux, now=None):
    """(highest CU the sub-channels take at once from now on, when, {service name: CU then}).
    Dropped services take none."""
    services = mux.get("services") or []
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    end = now + _horizon(services)
    best, best_at, sizes = _peak(services, [_timeline(mux, s, now, end) for s in services])
    names = {(s.get("name") or "unnamed"): cu for s, cu in zip(services, sizes)}
    return best, best_at, names


def peak_on_air(services, now=None, resizing=True):
    """(highest CU on air at once from now on, when it first happens, names on air then).

    Off-air services count 0: their sub-channel is still in the mux, but carries no audio.
    With resizing, a service in a bitrate slot counts at the slot's size."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    end = now + _horizon(services)
    best, best_at, sizes = _peak(services, [on_air_timeline(s, now, end, resizing) for s in services])
    names = [s.get("name") or "unnamed" for s, cu in zip(services, sizes) if cu]
    return best, (best_at if best else None), names


def capacity(mux, now=None):
    """{"start_cu", "now_cu", "peak_cu", "peak_at"} for an ensemble with reconfiguration on."""
    services = mux.get("services") or []
    now = now or datetime.now()
    peak, at, _ = peak_allocated(mux, now)
    return {
        "start_cu": sum(size_cu(start_size(mux, s)) for s in services if not starts_dropped(mux, s)),
        "now_cu": sum(size_cu(size_at(mux, s, now)) for s in services),
        "peak_cu": peak,
        "peak_at": ("now" if at and at <= now.replace(second=0, microsecond=0)
                    else describe_time(at, now) if at else None),
    }


def reconfig_errors(mux, now=None):
    """Problems with an ensemble's bitrate slots and off-air shrinking, as readable lines."""
    errors = []
    services = mux.get("services") or []
    used = False
    for pos, s in enumerate(services, 1):
        raw = s.get("reconfig") or {}
        if not (raw.get("slots") or raw.get("off_air")):
            continue
        used = True
        where = f"service {pos} ({s.get('name') or 'unnamed'})"
        try:
            normalize_reconfig(raw, s)
        except ReconfigError as e:
            errors.append(f"{where}: {e}.")
    if not reconfig_enabled(mux):
        return errors
    errors += settings_errors(mux)
    if errors or not used:
        return errors
    cap = capacity(mux, now)
    if cap["start_cu"] > TOTAL_CU:
        errors.append(f"the sub-channels that start in the ensemble (all but those dropped while off air) "
                      f"take {cap['start_cu']} CU, more than {TOTAL_CU}; the mux would not start.")
    if cap["peak_cu"] > TOTAL_CU:
        errors.append(f"the services on air need {cap['peak_cu']} CU at once ({cap['peak_at']}), "
                      f"more than {TOTAL_CU}.")
    return errors


# --- dropped services --------------------------------------------------------------------

def can_drop(mux, service):
    """Whether "drop from the ensemble while off air" is allowed for this service: anything but
    a primary service with secondary components (the mux drops a service only once all its
    secondary components are dropped)."""
    return is_secondary(service) or not secondaries_of(mux.get("services") or [], service)




def service_numbers_with_dynamic_bitrate(project):
    """Permanent numbers of the services whose encoder reads bitrate_file()."""
    out = set()
    for mux in project.get("multiplexes") or []:
        for s in mux.get("services") or []:
            if dynamic_bitrate(mux, s) and service_number(s):
                out.add(service_number(s))
    return out
