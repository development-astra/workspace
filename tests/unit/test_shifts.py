"""Shift validation (specification sections 5 and 4.6).

Each member needs at least one shift. A day can have more than one.
Reject overlaps, including overnight ones.      -- section 5

A shift whose end time is earlier than or equal to its start time
finishes the next day.                          -- section 4.6
"""

from __future__ import annotations

from datetime import time

import pytest

from app.services.shifts import (
    MINUTES_IN_WEEK,
    ShiftOverlap,
    ShiftSpec,
    duration_minutes,
    find_overlap,
    summarise,
    validate_shift_set,
    week_intervals,
)

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def shift(weekday: int, start: str, end: str) -> ShiftSpec:
    hour, minute = start.split(":")
    end_hour, end_minute = end.split(":")
    return ShiftSpec(
        weekday=weekday,
        start_time=time(int(hour), int(minute)),
        end_time=time(int(end_hour), int(end_minute)),
    )


class TestDuration:
    def test_a_daytime_shift_lasts_from_start_to_end(self):
        assert duration_minutes(shift(MON, "09:00", "17:00")) == 8 * 60

    def test_an_end_before_the_start_finishes_the_next_day(self):
        """Section 4.6, and test 15: 22:00 to 06:00 ends the next morning."""
        assert duration_minutes(shift(MON, "22:00", "06:00")) == 8 * 60

    def test_an_end_equal_to_the_start_is_a_full_day(self):
        """Section 4.6 says 'earlier than or equal to'."""
        assert duration_minutes(shift(MON, "08:00", "08:00")) == 24 * 60

    def test_a_shift_crossing_midnight_by_a_minute(self):
        assert duration_minutes(shift(MON, "23:59", "00:01")) == 2


class TestWeekIntervals:
    def test_a_daytime_shift_is_one_interval(self):
        assert week_intervals(shift(MON, "09:00", "17:00")) == [(540, 1020)]

    def test_a_tuesday_shift_starts_a_day_later(self):
        assert week_intervals(shift(TUE, "09:00", "17:00")) == [(1980, 2460)]

    def test_an_overnight_shift_runs_past_midnight(self):
        assert week_intervals(shift(MON, "22:00", "06:00")) == [(1320, 1800)]

    def test_a_sunday_night_shift_wraps_into_monday(self):
        """The week is a circle: Sunday 22:00 to 06:00 lands on Monday."""
        intervals = week_intervals(shift(SUN, "22:00", "06:00"))
        assert intervals == [(10080 - 120, MINUTES_IN_WEEK), (0, 360)]

    def test_the_week_is_7_times_24_hours(self):
        assert MINUTES_IN_WEEK == 7 * 24 * 60


class TestNoOverlap:
    def test_two_separate_days_do_not_overlap(self):
        assert find_overlap([shift(MON, "09:00", "17:00"), shift(TUE, "09:00", "17:00")]) is None

    def test_two_shifts_on_one_day_are_allowed(self):
        """Section 5: a day can have more than one."""
        assert find_overlap([shift(MON, "08:00", "12:00"), shift(MON, "13:00", "17:00")]) is None

    def test_touching_shifts_do_not_overlap(self):
        """Back-to-back is legal, and section 4.6 treats them as one stretch."""
        assert find_overlap([shift(MON, "08:00", "12:00"), shift(MON, "12:00", "16:00")]) is None

    def test_an_overnight_shift_beside_an_evening_one_is_fine(self):
        assert find_overlap([shift(MON, "22:00", "06:00"), shift(MON, "08:00", "16:00")]) is None


class TestOverlap:
    def test_a_plain_overlap_is_found(self):
        assert find_overlap([shift(MON, "09:00", "17:00"), shift(MON, "16:00", "20:00")])

    def test_a_contained_shift_is_found(self):
        assert find_overlap([shift(MON, "08:00", "20:00"), shift(MON, "10:00", "12:00")])

    def test_an_identical_shift_is_found(self):
        assert find_overlap([shift(MON, "09:00", "17:00"), shift(MON, "09:00", "17:00")])

    def test_an_overnight_shift_overlapping_the_next_morning_is_found(self):
        """Section 5 names this case: overlaps, including overnight ones."""
        assert find_overlap([shift(MON, "22:00", "06:00"), shift(TUE, "05:00", "09:00")])

    def test_a_sunday_night_shift_overlapping_monday_morning_is_found(self):
        """The wrap around the end of the week must be checked too."""
        assert find_overlap([shift(SUN, "22:00", "06:00"), shift(MON, "05:00", "09:00")])

    def test_a_twenty_four_hour_shift_overlaps_the_next_morning(self):
        """Monday 08:00 to 08:00 runs until Tuesday 08:00 (section 4.6)."""
        assert find_overlap([shift(MON, "08:00", "08:00"), shift(TUE, "07:00", "09:00")])

    def test_a_twenty_four_hour_shift_leaves_the_rest_of_the_week_free(self):
        assert find_overlap([shift(MON, "08:00", "08:00"), shift(WED, "09:00", "17:00")]) is None

    def test_the_overlap_names_both_shifts(self):
        found = find_overlap([shift(MON, "09:00", "17:00"), shift(MON, "16:00", "20:00")])
        assert found is not None
        first, second = found
        assert {first.weekday, second.weekday} == {MON}


class TestValidateShiftSet:
    def test_a_member_needs_at_least_one_shift(self):
        """Section 7.7: at least one weekly shift for members."""
        with pytest.raises(ShiftOverlap) as exc:
            validate_shift_set([], require_at_least_one=True)
        assert "at least one" in str(exc.value).lower()

    def test_an_admin_may_have_no_shifts(self):
        """Assumption A1: admins are not assigned tasks."""
        validate_shift_set([], require_at_least_one=False)

    def test_a_valid_set_passes(self):
        validate_shift_set(
            [shift(MON, "09:00", "17:00"), shift(WED, "22:00", "06:00")],
            require_at_least_one=True,
        )

    def test_an_overlapping_set_is_rejected(self):
        with pytest.raises(ShiftOverlap):
            validate_shift_set(
                [shift(MON, "09:00", "17:00"), shift(MON, "16:00", "20:00")],
                require_at_least_one=True,
            )

    def test_the_message_names_the_days(self):
        with pytest.raises(ShiftOverlap) as exc:
            validate_shift_set(
                [shift(MON, "22:00", "06:00"), shift(TUE, "05:00", "09:00")],
                require_at_least_one=True,
            )
        message = str(exc.value)
        assert "Monday" in message and "Tuesday" in message

    def test_a_weekday_outside_the_week_is_rejected(self):
        with pytest.raises(ShiftOverlap):
            validate_shift_set([shift(7, "09:00", "17:00")], require_at_least_one=True)


class TestSummarise:
    """The People list says a week in as few lines as it takes."""

    def test_the_same_hours_in_a_row_are_one_line(self):
        week = [shift(day, "06:00", "18:00") for day in (FRI, MON, WED, TUE, THU)]
        assert summarise(week) == ["Mon to Fri, 06:00 to 18:00"]

    def test_days_apart_and_pairs_are_named(self):
        assert summarise([shift(day, "09:00", "17:00") for day in (MON, WED, THU)]) == [
            "Mon, Wed, Thu, 09:00 to 17:00"
        ]

    def test_each_set_of_hours_has_its_own_line(self):
        assert summarise([shift(MON, "09:00", "17:00"), shift(SAT, "22:00", "06:00")]) == [
            "Mon, 09:00 to 17:00",
            "Sat, 22:00 to 06:00",
        ]

    def test_a_day_with_two_shifts_is_in_both(self):
        assert summarise([shift(MON, "08:00", "12:00"), shift(MON, "13:00", "17:00")]) == [
            "Mon, 08:00 to 12:00",
            "Mon, 13:00 to 17:00",
        ]

    def test_nobody_without_shifts_gets_a_line(self):
        assert summarise([]) == []
