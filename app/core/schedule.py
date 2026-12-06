"""On-air schedules for scheduled services (secondary components).

A service's "schedule" is:

    {
        "enabled": true,
        "slots": [
            {"days": [5, 6], "start": "14:00", "end": "18:00",
             "every_weeks": 1, "from": "2027-01-02", "until": ""}
        ]
    }

days are weekdays, Monday = 0. A slot runs from start to end on each of its days; an end at
or before the start runs past midnight into the next day (start == end is a full 24 hours).
every_weeks repeats the slot every N weeks, counted from the week of "from" (or from a fixed
Monday when "from" is empty). "from" and "until" (YYYY-MM-DD, inclusive, optional) limit the
dates a slot can start on.

Times are the server's local time. A disabled or missing schedule means always on air; an
enabled schedule with no slots means always off air.
"""
from datetime import date, datetime, time, timedelta

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_EVERY_WEEKS = 52
# Monday used to count week repeats when a slot has no "from" date.
_EPOCH_MONDAY = date(2024, 1, 1)

DEFAULT_OFFAIR_TEXT = "{label} is off air. Back {next}"
DEFAULT_OFFAIR_TEXT_NO_NEXT = "{label} is off air"


class ScheduleError(ValueError):
    pass


def _parse_time(value, what):
    try:
        h, m = str(value).strip().split(":")
        return time(int(h), int(m))
    except (ValueError, TypeError):
        raise ScheduleError(f"{what} '{value}' is not a time (HH:MM)")


def _parse_date(value, what):
    value = str(value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ScheduleError(f"{what} '{value}' is not a date (YYYY-MM-DD)")


def normalize_slot(slot):
    """A clean copy of one slot. Raises ScheduleError if it can't be used."""
    try:
        days = sorted({int(d) for d in slot.get("days") or []})
    except (TypeError, ValueError):
        raise ScheduleError("days must be weekday numbers (Monday = 0)")
    if not days:
        raise ScheduleError("pick at least one day")
    if any(d < 0 or d > 6 for d in days):
        raise ScheduleError("days must be 0 (Monday) to 6 (Sunday)")
    start = _parse_time(slot.get("start"), "start")
    end = _parse_time(slot.get("end"), "end")
    raw_every = slot.get("every_weeks")
    try:
        every = 1 if raw_every in (None, "") else int(raw_every)
    except (TypeError, ValueError):
        raise ScheduleError("repeat must be a number of weeks")
    if not 1 <= every <= MAX_EVERY_WEEKS:
        raise ScheduleError(f"repeat must be every 1 to {MAX_EVERY_WEEKS} weeks")
    first = _parse_date(slot.get("from"), "from")
    last = _parse_date(slot.get("until"), "until")
    if first and last and last < first:
        raise ScheduleError("'until' is before 'from'")
    return {
        "days": days,
        "start": start.strftime("%H:%M"),
        "end": end.strftime("%H:%M"),
        "every_weeks": every,
        "from": first.isoformat() if first else "",
        "until": last.isoformat() if last else "",
    }


def normalize_schedule(schedule):
    """A clean copy of a schedule. Raises ScheduleError naming the slot that is wrong."""
    schedule = schedule or {}
    slots = []
    for n, slot in enumerate(schedule.get("slots") or [], 1):
        try:
            slots.append(normalize_slot(slot))
        except ScheduleError as e:
            raise ScheduleError(f"time slot {n}: {e}")
    return {"enabled": bool(schedule.get("enabled")), "slots": slots}


def schedule_error(service):
    """Why the service's schedule can't be used, or None."""
    try:
        normalize_schedule(service.get("schedule"))
    except ScheduleError as e:
        return f"schedule {e}"
    return None


def is_scheduled(service):
    return bool((service.get("schedule") or {}).get("enabled"))


def _windows_starting_on(slot, day):
    """(start, end) datetimes of the slot's window that starts on this date, if any."""
    if day.weekday() not in slot["days"]:
        return None
    first = _parse_date(slot["from"], "from")
    last = _parse_date(slot["until"], "until")
    if (first and day < first) or (last and day > last):
        return None
    anchor = first or _EPOCH_MONDAY
    anchor_monday = anchor - timedelta(days=anchor.weekday())
    week = (day - timedelta(days=day.weekday()) - anchor_monday).days // 7
    if week % slot["every_weeks"]:
        return None
    start_t = _parse_time(slot["start"], "start")
    end_t = _parse_time(slot["end"], "end")
    start = datetime.combine(day, start_t)
    end = datetime.combine(day, end_t)
    if end <= start:
        end += timedelta(days=1)
    return start, end


def _clean_slots(service):
    try:
        return normalize_schedule(service.get("schedule"))["slots"]
    except ScheduleError:
        return []


def is_on_air(service, now=None):
    """Whether the service should carry its live stream now."""
    if not is_scheduled(service):
        return True
    now = now or datetime.now()
    for slot in _clean_slots(service):
        # A window that started yesterday can still be running past midnight.
        for day in (now.date() - timedelta(days=1), now.date()):
            w = _windows_starting_on(slot, day)
            if w and w[0] <= now < w[1]:
                return True
    return False


def _transitions(service, now, horizon_days):
    for slot in _clean_slots(service):
        for offset in range(-1, horizon_days + 1):
            w = _windows_starting_on(slot, now.date() + timedelta(days=offset))
            if w:
                yield w


def next_on_air(service, now=None, horizon_days=7 * MAX_EVERY_WEEKS + 7):
    """When the service next goes on air (a datetime after now), or None if it never does."""
    if not is_scheduled(service):
        return None
    now = now or datetime.now()
    starts = [s for s, e in _transitions(service, now, horizon_days) if s > now]
    return min(starts, default=None)


def next_off_air(service, now=None, horizon_days=7 * MAX_EVERY_WEEKS + 7):
    """When the current on-air window ends, joining windows that touch, or None."""
    if not is_on_air(service, now):
        return None
    now = now or datetime.now()
    windows = sorted(_transitions(service, now, horizon_days))
    end = now
    moved = True
    while moved:
        moved = False
        for s, e in windows:
            if s <= end < e:
                end, moved = e, True
    return end if end != now else None


def describe_time(when, now=None):
    """'today 14:00', 'tomorrow 09:30', 'Sat 14:00' or 'Sat 3 Jul 14:00' for further out."""
    now = now or datetime.now()
    hm = when.strftime("%H:%M")
    days = (when.date() - now.date()).days
    if days == 0:
        return f"today {hm}"
    if days == 1:
        return f"tomorrow {hm}"
    if days < 7:
        return f"{DAY_NAMES[when.weekday()]} {hm}"
    return f"{DAY_NAMES[when.weekday()]} {when.day} {when.strftime('%b')} {hm}"


def describe_slot(slot):
    """'Sat, Sun 14:00-18:00, every 2 weeks, from 2027-01-02'."""
    days = slot.get("days") or []
    if days == list(range(7)):
        text = "Every day"
    elif days == list(range(5)):
        text = "Mon-Fri"
    else:
        text = ", ".join(DAY_NAMES[d] for d in days)
    text += f" {slot.get('start')}-{slot.get('end')}"
    every = int(slot.get("every_weeks") or 1)
    if every > 1:
        text += f", every {every} weeks"
    if slot.get("from"):
        text += f", from {slot['from']}"
    if slot.get("until"):
        text += f", until {slot['until']}"
    return text


def status(service, now=None):
    """{"on_air": bool, "text": "On air until 18:00" / "Off air, back Sat 14:00" / ...}"""
    now = now or datetime.now()
    if not is_scheduled(service):
        return {"on_air": True, "text": "Always on air"}
    if is_on_air(service, now):
        end = next_off_air(service, now)
        return {"on_air": True, "text": f"On air until {describe_time(end, now)}" if end else "On air"}
    nxt = next_on_air(service, now)
    return {"on_air": False,
            "text": f"Off air, back {describe_time(nxt, now)}" if nxt else "Off air, nothing scheduled"}


def offair_text(service, now=None):
    """The DLS text while off air. The service can set its own with {label} and {next}."""
    now = now or datetime.now()
    label = service.get("name") or "This service"
    nxt = next_on_air(service, now)
    custom = str(service.get("offair_text") or "").strip()
    if custom:
        template = custom
    else:
        template = DEFAULT_OFFAIR_TEXT if nxt else DEFAULT_OFFAIR_TEXT_NO_NEXT
    text = template.replace("{label}", label).replace("{next}", describe_time(nxt, now) if nxt else "later")
    return text[:128]  # DLS holds at most 128 bytes; the PAD encoder trims multi-byte text further
