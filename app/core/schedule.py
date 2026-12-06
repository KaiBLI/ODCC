"""On-air hours for services and secondary components.

A service's "schedule" is:

    {
        "always_on": false,
        "slots": [
            {"days": [5, 6], "start": "14:00", "end": "18:00",
             "every_weeks": 1, "from": "2027-01-02", "until": ""}
        ]
    }

always_on (24/7) is the default for services: a missing schedule is 24/7. Otherwise the
service is on air only inside its slots; with no slots it is always off air.

days are weekdays, Monday = 0. A slot runs from start to end on each of its days; an end at
or before the start runs past midnight into the next day (start == end is a full 24 hours).
every_weeks repeats the slot every N weeks, counted from the week of "from" (or from a fixed
Monday when "from" is empty). "from" and "until" (YYYY-MM-DD, inclusive, optional) limit the
dates a slot can start on. Times are the server's local time.

Off air, the service stays in the ensemble (radios keep finding it), but odcc-scheduler
disables its subchannel's input in ODR-DabMux and stops its encoder.
"""
from datetime import date, datetime, time, timedelta

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_EVERY_WEEKS = 52
# Monday used to count week repeats when a slot has no "from" date.
_EPOCH_MONDAY = date(2024, 1, 1)
ALWAYS_ON = {"always_on": True, "slots": []}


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


def _always_on(schedule):
    if not schedule:
        return True
    if "always_on" in schedule:
        return bool(schedule["always_on"])
    # Early branch builds stored "enabled" (follow the slots) instead.
    return not schedule.get("enabled", False)


def normalize_schedule(schedule):
    """A clean copy of a schedule. Raises ScheduleError naming the slot that is wrong.

    Slots are kept (and checked) even when the schedule is 24/7, so ticking 24/7 and
    unticking it again gives the old hours back."""
    schedule = schedule or {}
    slots = []
    for n, slot in enumerate(schedule.get("slots") or [], 1):
        try:
            slots.append(normalize_slot(slot))
        except ScheduleError as e:
            raise ScheduleError(f"time slot {n}: {e}")
    return {"always_on": _always_on(schedule), "slots": slots}


def schedule_error(service):
    """Why the service's schedule can't be used, or None."""
    try:
        normalize_schedule(service.get("schedule"))
    except ScheduleError as e:
        return f"schedule {e}"
    return None


def is_scheduled(service):
    """True if the service follows on-air hours rather than running 24/7."""
    return not _always_on(service.get("schedule"))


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
    start = datetime.combine(day, _parse_time(slot["start"], "start"))
    end = datetime.combine(day, _parse_time(slot["end"], "end"))
    if end <= start:
        end += timedelta(days=1)
    return start, end


def _clean_slots(service):
    try:
        return normalize_schedule(service.get("schedule"))["slots"]
    except ScheduleError:
        return []


def is_on_air(service, now=None):
    """Whether the service should be on air now."""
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


def windows(service, start, end):
    """[(on, off)] on-air windows overlapping start..end, clipped to it and merged.

    A 24/7 service gives one window covering the whole range."""
    if not is_scheduled(service):
        return [(start, end)]
    out = []
    days = (end.date() - start.date()).days
    for slot in _clean_slots(service):
        for offset in range(-1, days + 1):
            w = _windows_starting_on(slot, start.date() + timedelta(days=offset))
            if w and w[1] > start and w[0] < end:
                out.append((max(w[0], start), min(w[1], end)))
    out.sort()
    merged = []
    for s, e in out:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


HORIZON_DAYS = 7 * MAX_EVERY_WEEKS + 7


def next_on_air(service, now=None):
    """When the service next goes on air (a datetime after now), or None if it never does."""
    if not is_scheduled(service):
        return None
    now = now or datetime.now()
    later = [s for s, _ in windows(service, now, now + timedelta(days=HORIZON_DAYS)) if s > now]
    return min(later, default=None)


def next_off_air(service, now=None):
    """When the current on-air window ends (touching windows joined up), or None."""
    if not is_scheduled(service) or not is_on_air(service, now):
        return None
    now = now or datetime.now()
    for s, e in windows(service, now, now + timedelta(days=HORIZON_DAYS)):
        if s <= now < e:
            return e
    return None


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
    """{"on_air": bool, "text": "24/7" / "On air until 18:00" / "Off air, back Sat 14:00" / ...}"""
    now = now or datetime.now()
    if not is_scheduled(service):
        return {"on_air": True, "text": "On air 24/7"}
    if is_on_air(service, now):
        end = next_off_air(service, now)
        return {"on_air": True, "text": f"On air until {describe_time(end, now)}" if end else "On air"}
    nxt = next_on_air(service, now)
    return {"on_air": False,
            "text": f"Off air, back {describe_time(nxt, now)}" if nxt else "Off air, nothing scheduled"}
