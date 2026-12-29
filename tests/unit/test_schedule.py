"""Turning weekly shifts into real instants (specification section 4.6).

    Calculate `auto_handover_at` when work starts, in the member's own time
    zone, and store it in UTC.

This is the part of the handover that has to be right before anything else
can be: if the deadline is wrong, the task hands over at the wrong moment and
nobody can see why. Everything here is pure, so the tests choose the moment.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.services import schedule
from app.services.shifts import ShiftSpec

MONDAY, TUESDAY, WEDNESDAY, SATURDAY, SUNDAY = 0, 1, 2, 5, 6


class Person:
    """Only what the module reads: a time zone and some shifts."""

    def __init__(self, timezone: str, shifts: list[ShiftSpec]):
        self.timezone = timezone
        self.shifts = shifts


def at(hour: int, minute: int = 0) -> time:
    return time(hour, minute)


def shift(weekday: int, start: str, end: str) -> ShiftSpec:
    start_hour, start_minute = (int(part) for part in start.split(":"))
    end_hour, end_minute = (int(part) for part in end.split(":"))
    return ShiftSpec(weekday, at(start_hour, start_minute), at(end_hour, end_minute))


def utc(year, month, day, hour, minute=0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


# 2026-03-02 is a Monday. 2026-03-29 is when British Summer Time starts,
# and 2026-10-25 is when it ends.


def test_a_day_shift_hands_over_at_its_end():
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 10)) == utc(2026, 3, 2, 17)


def test_the_end_is_worked_out_in_the_members_own_time_zone():
    """09:00 to 17:00 in Lisbon is not 09:00 to 17:00 in Sydney."""
    lisbon = Person("Europe/Lisbon", [shift(MONDAY, "09:00", "17:00")])
    sydney = Person("Australia/Sydney", [shift(MONDAY, "09:00", "17:00")])

    assert schedule.auto_handover_at(lisbon, now=utc(2026, 3, 2, 10)) == utc(2026, 3, 2, 17)
    # Sydney is 11 hours ahead in March, so its Monday ends at 06:00 UTC.
    assert schedule.auto_handover_at(sydney, now=utc(2026, 3, 1, 23)) == utc(2026, 3, 2, 6)


def test_an_overnight_shift_ends_the_next_morning():
    """Specification test 15: a shift from 22:00 to 06:00 ends the next morning."""
    person = Person("UTC", [shift(MONDAY, "22:00", "06:00")])
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 23)) == utc(2026, 3, 3, 6)
    # Still inside it after midnight.
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 3, 2)) == utc(2026, 3, 3, 6)


def test_a_shift_that_wraps_the_end_of_the_week_is_still_one_shift():
    person = Person("UTC", [shift(SUNDAY, "22:00", "06:00")])
    # Sunday 2026-03-08 at 23:00 runs into Monday the 9th.
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 8, 23)) == utc(2026, 3, 9, 6)


def test_back_to_back_shifts_are_treated_as_one():
    """Section 4.6, so a double shift is not cut in half."""
    person = Person(
        "UTC",
        [shift(MONDAY, "08:00", "12:00"), shift(MONDAY, "12:00", "20:00")],
    )
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 9)) == utc(2026, 3, 2, 20)


def test_back_to_back_shifts_across_midnight_are_treated_as_one():
    person = Person(
        "UTC",
        [shift(MONDAY, "20:00", "02:00"), shift(TUESDAY, "02:00", "10:00")],
    )
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 21)) == utc(2026, 3, 3, 10)


def test_a_gap_is_not_bridged():
    """An hour off is still off, so the task hands over at the break."""
    person = Person(
        "UTC",
        [shift(MONDAY, "08:00", "12:00"), shift(MONDAY, "13:00", "17:00")],
    )
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 9)) == utc(2026, 3, 2, 12)


def test_off_shift_work_gets_four_hours():
    """Assumption A6: work outside a shift is allowed, and limited."""
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    started = utc(2026, 3, 3, 10)  # Tuesday, no shift at all.
    assert schedule.auto_handover_at(person, now=started) == started + timedelta(hours=4)


def test_the_limit_is_configurable():
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    started = utc(2026, 3, 3, 10)
    assert schedule.auto_handover_at(
        person, now=started, off_shift_limit_hours=2
    ) == started + timedelta(hours=2)


def test_a_shift_starting_inside_the_limit_wins():
    """Section 4.6: if a shift begins within that time, use its end."""
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    # Two hours before the shift starts, so the shift is inside the window.
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 7)) == utc(2026, 3, 2, 17)


def test_a_shift_starting_after_the_limit_does_not_win():
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    started = utc(2026, 3, 2, 4)  # Five hours early.
    assert schedule.auto_handover_at(person, now=started) == started + timedelta(hours=4)


def test_starting_exactly_when_the_shift_starts_is_on_shift():
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 9)) == utc(2026, 3, 2, 17)


def test_starting_exactly_when_the_shift_ends_is_off_shift():
    """The interval is half-open, so 17:00 belongs to what comes next."""
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    started = utc(2026, 3, 2, 17)
    assert schedule.auto_handover_at(person, now=started) == started + timedelta(hours=4)


def test_a_member_with_no_shifts_gets_the_off_shift_limit():
    person = Person("UTC", [])
    started = utc(2026, 3, 2, 10)
    assert schedule.auto_handover_at(person, now=started) == started + timedelta(hours=4)


# ---- Specification test 16 -----------------------------------------------
#
#     Shifts are correct across both daylight-saving changes.
#
# Both directions, and both a day shift (which keeps its local hours) and a
# night shift that runs through the change itself (which is genuinely an
# hour shorter or longer than usual).


def test_a_shift_keeps_its_local_hours_when_the_clocks_go_forward():
    """British Summer Time starts at 01:00 UTC on 2026-03-29, a Sunday."""
    person = Person("Europe/London", [shift(MONDAY, "09:00", "17:00")])

    before = schedule.auto_handover_at(person, now=utc(2026, 3, 23, 10))
    after = schedule.auto_handover_at(person, now=utc(2026, 3, 30, 9))

    assert before == utc(2026, 3, 23, 17)  # 17:00 GMT
    assert after == utc(2026, 3, 30, 16)  # 17:00 BST is 16:00 UTC


def test_a_shift_keeps_its_local_hours_when_the_clocks_go_back():
    """British Summer Time ends at 01:00 UTC on 2026-10-25, a Sunday."""
    person = Person("Europe/London", [shift(MONDAY, "09:00", "17:00")])

    before = schedule.auto_handover_at(person, now=utc(2026, 10, 19, 9))
    after = schedule.auto_handover_at(person, now=utc(2026, 10, 26, 10))

    assert before == utc(2026, 10, 19, 16)  # 17:00 BST
    assert after == utc(2026, 10, 26, 17)  # 17:00 GMT


def test_a_night_shift_through_the_spring_change_loses_an_hour():
    """Sunday 22:00 to Monday 06:00 across the forward change is seven hours."""
    person = Person("Europe/London", [shift(SATURDAY, "22:00", "06:00")])
    # Saturday 2026-03-28 22:00 GMT = 22:00 UTC. The clocks go forward at
    # 01:00 UTC, so 06:00 local on Sunday is 05:00 UTC: seven hours of work.
    start = utc(2026, 3, 28, 23)
    end = schedule.auto_handover_at(person, now=start)
    assert end == utc(2026, 3, 29, 5)


def test_a_night_shift_through_the_autumn_change_gains_an_hour():
    person = Person("Europe/London", [shift(SATURDAY, "22:00", "06:00")])
    # Saturday 2026-10-24 22:00 BST = 21:00 UTC. The clocks go back at 01:00
    # UTC, so 06:00 local on Sunday is 06:00 UTC: nine hours of work.
    start = utc(2026, 10, 24, 22)
    end = schedule.auto_handover_at(person, now=start)
    assert end == utc(2026, 10, 25, 6)


# ---- The small helpers the rest of the application uses -------------------


def test_is_on_shift_says_what_the_assignee_picker_needs():
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    assert schedule.is_on_shift(person, now=utc(2026, 3, 2, 10)) is True
    assert schedule.is_on_shift(person, now=utc(2026, 3, 2, 18)) is False


def test_next_shift_start_is_what_the_previous_worker_waits_for():
    """Assumption A8 turns on this: they may retake it on their next shift."""
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    assert schedule.next_shift_start(person, now=utc(2026, 3, 2, 18)) == utc(2026, 3, 9, 9)
    # While on shift, the next start is the one you are in.
    assert schedule.next_shift_start(person, now=utc(2026, 3, 2, 10)) == utc(2026, 3, 2, 9)


def test_an_unknown_time_zone_falls_back_rather_than_failing():
    """A bad profile must never stop someone starting work."""
    person = Person("Mars/Olympus", [shift(MONDAY, "09:00", "17:00")])
    assert schedule.auto_handover_at(person, now=utc(2026, 3, 2, 10)) == utc(2026, 3, 2, 17)


def test_now_must_be_aware():
    """A naive moment here would silently mean the wrong instant."""
    person = Person("UTC", [shift(MONDAY, "09:00", "17:00")])
    with pytest.raises(ValueError, match="time zone"):
        schedule.auto_handover_at(person, now=datetime(2026, 3, 2, 10))
