"""Weekly shifts as real instants (specification section 4.6).

    Calculate `auto_handover_at` when work starts, in the member's own time
    zone, and store it in UTC.
    ...
    Use `zoneinfo`, so daylight-saving changes are handled correctly.

`app.services.shifts` treats the week as a circle of minutes, which is all
that is needed to reject overlaps. This module is the other half: it puts
those shifts on the calendar, where daylight saving exists and where a
"Monday 09:00" is a different number of hours away depending on the month.

The method is deliberately plain. A shift is turned into a *local* wall-clock
start, that local time is attached to the member's zone, and only then is it
converted to UTC. Doing it that way means the clocks changing moves the
instant, not the shift: 09:00 to 17:00 stays 09:00 to 17:00 for the person
working it, which is what they agreed to, and a night shift across a change
is genuinely seven or nine hours long.

Everything here is pure. `now` is always passed in.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.clock import zone_for
from app.services.shifts import ShiftLike, duration_minutes

#: Assumption A6, overridden by OFF_SHIFT_LIMIT_HOURS in the configuration.
DEFAULT_OFF_SHIFT_LIMIT_HOURS = 4

#: How far either side of `now` to build the calendar. One week each way is
#: more than enough for a weekly pattern, and keeps the work trivial.
_WEEKS = (-1, 0, 1)

Window = tuple[datetime, datetime]


def _require_aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone; a naive moment is not an instant.")
    return now.astimezone(UTC)


def _occurrence(shift: ShiftLike, monday_local: datetime, zone) -> Window:
    """One run of `shift` in the local week beginning `monday_local`."""
    local_start = (monday_local + timedelta(days=shift.weekday)).replace(
        hour=shift.start_time.hour,
        minute=shift.start_time.minute,
        second=0,
        microsecond=0,
    )
    # The length is in wall-clock minutes, so adding it in local time is what
    # keeps the end at the hour the member agreed to. Converting afterwards is
    # what makes a night shift across a clock change the right length.
    local_end = local_start + timedelta(minutes=duration_minutes(shift))
    return (
        local_start.replace(tzinfo=zone).astimezone(UTC),
        local_end.replace(tzinfo=zone).astimezone(UTC),
    )


def windows(person, *, now: datetime) -> list[Window]:
    """Every shift around `now` as a UTC interval, back-to-back runs merged.

    Section 4.6 asks for back-to-back shifts to be treated as one, so a
    member working a double does not hand over in the middle of it.
    """
    now = _require_aware(now)
    zone = zone_for(person)
    shifts = list(getattr(person, "shifts", None) or [])
    if not shifts:
        return []

    local_now = now.astimezone(zone)
    this_monday = (local_now - timedelta(days=local_now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0, tzinfo=None
    )

    found = [
        _occurrence(shift, this_monday + timedelta(weeks=week), zone)
        for week in _WEEKS
        for shift in shifts
    ]
    found.sort()

    merged: list[Window] = []
    for start, end in found:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def current_window(person, *, now: datetime) -> Window | None:
    """The stretch of shift `now` falls inside, if any.

    Half-open: the moment a shift ends belongs to whatever comes next, so a
    member who starts work at exactly 17:00 is off shift.
    """
    now = _require_aware(now)
    for start, end in windows(person, now=now):
        if start <= now < end:
            return (start, end)
    return None


def next_window(person, *, now: datetime) -> Window | None:
    """The next stretch of shift that has not started yet."""
    now = _require_aware(now)
    for start, end in windows(person, now=now):
        if start > now:
            return (start, end)
    return None


def is_on_shift(person, *, now: datetime) -> bool:
    return current_window(person, now=now) is not None


def next_shift_start(person, *, now: datetime) -> datetime | None:
    """When this person is next at work, counting the shift they are in.

    Assumption A8 rests on this: the previous worker may retake a task that
    nobody else has taken, on their next shift.
    """
    now = _require_aware(now)
    current = current_window(person, now=now)
    if current is not None:
        return current[0]
    following = next_window(person, now=now)
    return following[0] if following else None


def off_shift_limit(off_shift_limit_hours: int | None = None) -> timedelta:
    """How long work off shift may run (assumption A6)."""
    hours = off_shift_limit_hours
    if hours is None:
        from flask import current_app

        try:
            hours = current_app.config.get("OFF_SHIFT_LIMIT_HOURS")
        except RuntimeError:  # No application context: a pure call in a test.
            hours = None
    return timedelta(hours=hours if hours is not None else DEFAULT_OFF_SHIFT_LIMIT_HOURS)


def auto_handover_at(
    person,
    *,
    now: datetime,
    off_shift_limit_hours: int | None = None,
) -> datetime:
    """When this work must hand over if nobody ends it first.

    Section 4.6, in order:

    * inside a shift, the end of that shift, counting back-to-back shifts
      as one;
    * otherwise up to `OFF_SHIFT_LIMIT_HOURS` of work, unless a shift begins
      inside that window, in which case the end of that shift.
    """
    now = _require_aware(now)
    stretch = current_window(person, now=now)
    if stretch is not None:
        return stretch[1]

    limit = now + off_shift_limit(off_shift_limit_hours)
    following = next_window(person, now=now)
    if following is not None and following[0] <= limit:
        return following[1]
    return limit
