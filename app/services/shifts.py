"""Shifts: the week as a circle (specification sections 4.6, 5 and 7.7).

A shift is weekly and recurring, written in the member's own time zone. Two
rules from the specification shape everything here:

    A shift whose end time is earlier than or equal to its start time
    finishes the next day.                                     -- section 4.6

    Reject overlaps, including overnight ones.                  -- section 5

An overnight shift on Sunday runs into Monday, so the week has to be treated
as a circle rather than seven separate days. Every shift is mapped onto a
timeline of minutes from Monday 00:00, splitting at the end of the week where
it wraps; overlap is then a plain interval comparison.

Turning a shift into real dates and times, which is where `zoneinfo` and
daylight saving come in, belongs to step 6 with `auto_handover_at`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import time
from typing import Protocol

MINUTES_IN_DAY = 24 * 60
MINUTES_IN_WEEK = 7 * MINUTES_IN_DAY

WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


class ShiftLike(Protocol):
    """What this module needs: the Shift model and ShiftSpec both satisfy it."""

    weekday: int
    start_time: time
    end_time: time


@dataclass(frozen=True)
class ShiftSpec:
    """A shift that is not (yet) a database row — a form submission, say."""

    weekday: int
    start_time: time
    end_time: time


class ShiftOverlap(ValueError):
    """A set of shifts breaks a section 5 rule."""


def weekday_name(weekday: int) -> str:
    return WEEKDAY_NAMES[weekday % 7]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def duration_minutes(shift: ShiftLike) -> int:
    """How long the shift lasts.

    Section 4.6: an end earlier than *or equal to* the start finishes the next
    day, so an equal pair is a full twenty-four hours rather than nothing.
    """
    start = _minutes(shift.start_time)
    end = _minutes(shift.end_time)
    if end > start:
        return end - start
    return end + MINUTES_IN_DAY - start


def week_intervals(shift: ShiftLike) -> list[tuple[int, int]]:
    """The shift as half-open intervals of minutes from Monday 00:00.

    A shift that runs past the end of Sunday comes back as two intervals: one
    ending at the end of the week, one starting at the beginning of it.
    """
    start = shift.weekday * MINUTES_IN_DAY + _minutes(shift.start_time)
    end = start + duration_minutes(shift)

    if end <= MINUTES_IN_WEEK:
        return [(start, end)]
    return [(start, MINUTES_IN_WEEK), (0, end - MINUTES_IN_WEEK)]


def _intervals_overlap(first: tuple[int, int], second: tuple[int, int]) -> bool:
    # Half-open: touching at an endpoint is not an overlap, so back-to-back
    # shifts are allowed (and section 4.6 treats them as one stretch).
    return first[0] < second[1] and second[0] < first[1]


def overlaps(first: ShiftLike, second: ShiftLike) -> bool:
    return any(
        _intervals_overlap(one, other)
        for one in week_intervals(first)
        for other in week_intervals(second)
    )


def find_overlap(shifts: list[ShiftLike]) -> tuple[ShiftLike, ShiftLike] | None:
    """Return the first overlapping pair, or None when the set is valid."""
    for index, first in enumerate(shifts):
        for second in shifts[index + 1 :]:
            if overlaps(first, second):
                return first, second
    return None


def describe(shift: ShiftLike) -> str:
    """A shift as a person would read it."""
    start = shift.start_time.strftime("%H:%M")
    end = shift.end_time.strftime("%H:%M")
    if duration_minutes(shift) + _minutes(shift.start_time) > MINUTES_IN_DAY:
        return f"{weekday_name(shift.weekday)} {start} to {end} the next day"
    return f"{weekday_name(shift.weekday)} {start} to {end}"


def _days(weekdays: list[int]) -> str:
    """ "Mon to Fri", or "Mon, Wed" when the days are not in a row."""
    runs: list[list[int]] = []
    for day in weekdays:
        if runs and day == runs[-1][-1] + 1:
            runs[-1].append(day)
        else:
            runs.append([day])

    parts = []
    for run in runs:
        names = [weekday_name(day)[:3] for day in run]
        # Two days are shorter named than spanned.
        parts += [f"{names[0]} to {names[-1]}"] if len(run) > 2 else names
    return ", ".join(parts)


def summarise(shifts: Iterable[ShiftLike]) -> list[str]:
    """A week in as few lines as it takes: one for each set of hours.

    Five days of the same hours are "Mon to Fri, 06:00 to 18:00". For a list
    of people; anywhere the exact shifts matter, use :func:`describe`.
    """
    days: dict[tuple[time, time], list[int]] = {}
    for shift in sorted(shifts, key=lambda item: (item.weekday, item.start_time)):
        days.setdefault((shift.start_time, shift.end_time), []).append(shift.weekday)

    return [
        f"{_days(weekdays)}, {start:%H:%M} to {end:%H:%M}"
        for (start, end), weekdays in days.items()
    ]


def validate_shift_set(shifts: list[ShiftLike], *, require_at_least_one: bool) -> None:
    """Raise :class:`ShiftOverlap` if the set breaks a rule.

    `require_at_least_one` is true for members (section 7.7) and false for
    admins, who are not assigned tasks (assumption A1).
    """
    if require_at_least_one and not shifts:
        raise ShiftOverlap("Add at least one weekly shift.")

    for shift in shifts:
        if not 0 <= shift.weekday <= 6:
            raise ShiftOverlap(
                f"{shift.weekday} is not a day of the week. Use 0 for Monday to 6 for Sunday."
            )

    found = find_overlap(shifts)
    if found is not None:
        first, second = found
        raise ShiftOverlap(f"These shifts overlap: {describe(first)}, and {describe(second)}.")
