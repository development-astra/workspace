"""The clock (specification section 11, decision D23).

Everything is stored in UTC and shown where the reader is. Overdue is a
judgement about a calendar day, so two people in different zones can disagree
about the same task and both be right.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.services import clock


class Person:
    def __init__(self, timezone):
        self.timezone = timezone


def test_now_is_always_aware_and_utc():
    moment = clock.utc_now()
    assert moment.tzinfo is not None
    assert moment.utcoffset() == timedelta(0)


def test_a_moment_is_shown_where_the_reader_is():
    moment = datetime(2026, 6, 1, 22, 30, tzinfo=UTC)
    assert clock.to_local(moment, Person("Europe/Lisbon")).hour == 23
    assert clock.to_local(moment, Person("Australia/Sydney")).hour == 8


def test_two_readers_can_be_on_different_days():
    """The reason overdue has to be worked out per reader."""
    moment = datetime(2026, 6, 1, 22, 30, tzinfo=UTC)
    assert clock.today_for(Person("Europe/London"), moment) == date(2026, 6, 1)
    assert clock.today_for(Person("Australia/Sydney"), moment) == date(2026, 6, 2)


def test_a_naive_moment_is_read_as_utc():
    """Rows written before a column was made aware must not shift by hours."""
    naive = datetime(2026, 6, 1, 22, 30)
    assert clock.to_local(naive, Person("UTC")).hour == 22


def test_a_missing_time_zone_falls_back_rather_than_failing():
    assert clock.today_for(None, datetime(2026, 6, 1, 12, 0, tzinfo=UTC)) == date(2026, 6, 1)
    assert clock.zone_for(Person(None)) == clock.zone_for(Person("UTC"))


def test_a_nonsense_time_zone_does_not_break_the_page():
    """A bad profile value must never be able to take a screen down."""
    assert clock.zone_for(Person("Mars/Olympus")) == clock.zone_for(Person("UTC"))
    assert clock.zone_for(Person("../../etc/passwd")) == clock.zone_for(Person("UTC"))


def test_summer_time_is_handled_by_the_zone_not_by_an_offset():
    winter = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    summer = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
    london = Person("Europe/London")
    assert clock.to_local(winter, london).hour == 12
    assert clock.to_local(summer, london).hour == 13
