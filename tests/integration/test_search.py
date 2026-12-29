"""Searching and sorting (specification sections 3 and 7.1).

The one thing that must never slip here is section 3: a search is still a
listing of tasks, so a member searching the whole application finds only
their own work. The rest is about the sort control meaning the same thing
wherever it is used.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.extensions import db
from app.services import search
from tests.factories import make_admin, make_board, make_member, make_task


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    ops = make_board(name="Operations", actor=admin)
    other = make_board(name="Marketing", actor=admin)

    today = date(2026, 3, 10)
    hers = make_task(
        board=ops,
        title="Chase the Harbour Lane invoice",
        description="The October invoice has not arrived.",
        assignees=[maria],
        actor=admin,
        due_date=today + timedelta(days=1),
        priority="high",
        position=1024,
    )
    also_hers = make_task(
        board=ops,
        title="Book the van service",
        assignees=[maria],
        actor=admin,
        priority="urgent",
        position=2048,
    )
    his = make_task(
        board=other,
        title="Harbour Lane photo shoot",
        assignees=[sam],
        actor=admin,
        due_date=today - timedelta(days=3),
        position=3072,
    )
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "ops": ops,
        "other": other,
        "hers": hers,
        "also_hers": also_hers,
        "his": his,
        "today": today,
    }


def found(user, **kwargs) -> list[str]:
    return [task.title for task in db.session.scalars(search.search(user, **kwargs))]


# ---- What somebody typed --------------------------------------------------


class TestWhatWasTyped:
    def test_an_empty_search_is_everything_you_can_see(self, world):
        assert len(found(world["maria"])) == 2

    def test_a_word_from_the_title(self, world):
        assert found(world["maria"], text="harbour") == ["Chase the Harbour Lane invoice"]

    def test_case_is_ignored(self, world):
        assert found(world["maria"], text="HARBOUR") == ["Chase the Harbour Lane invoice"]

    def test_a_word_from_the_description(self, world):
        assert found(world["maria"], text="October") == ["Chase the Harbour Lane invoice"]

    def test_part_of_a_word_counts(self, world):
        assert found(world["maria"], text="arbou") == ["Chase the Harbour Lane invoice"]

    def test_spaces_around_it_do_not_matter(self, world):
        assert search.clean_query("  harbour  lane  ") == "harbour lane"

    def test_a_very_long_search_is_cut_rather_than_refused(self):
        assert len(search.clean_query("x" * 500)) == search.QUERY_MAX

    def test_a_percent_sign_is_a_percent_sign(self, world):
        """Not a wildcard: a search for "%" must not match everything."""
        assert found(world["maria"], text="%") == []

    def test_an_underscore_is_an_underscore(self, world):
        assert found(world["maria"], text="_") == []


# ---- Section 3 ------------------------------------------------------------


class TestWhoFindsWhat:
    def test_a_member_never_finds_somebody_elses_task(self, world):
        # Both titles contain "Harbour Lane"; only one of them is hers.
        assert found(world["maria"], text="Harbour Lane") == ["Chase the Harbour Lane invoice"]

    def test_an_admin_finds_both(self, world):
        assert sorted(found(world["admin"], text="Harbour Lane")) == [
            "Chase the Harbour Lane invoice",
            "Harbour Lane photo shoot",
        ]

    def test_a_board_narrows_it(self, world):
        assert found(world["admin"], board_id=world["other"].id) == ["Harbour Lane photo shoot"]


# ---- The sort control -----------------------------------------------------


class TestSorting:
    def test_an_unknown_sort_is_the_default_and_not_an_error(self):
        assert search.clean_sort("sideways") == search.DEFAULT_SORT
        assert search.clean_sort(None) == search.DEFAULT_SORT

    def test_every_sort_the_control_offers_works(self, world):
        for name, _ in search.SORTS:
            assert len(found(world["admin"], sort=name)) == 3

    def test_board_order_is_the_order_of_the_board(self, world):
        assert found(world["admin"], sort="board") == [
            "Chase the Harbour Lane invoice",
            "Book the van service",
            "Harbour Lane photo shoot",
        ]

    def test_due_date_puts_the_soonest_first(self, world):
        assert found(world["admin"], sort="due")[:2] == [
            "Harbour Lane photo shoot",
            "Chase the Harbour Lane invoice",
        ]

    def test_no_due_date_goes_last_not_first(self, world):
        assert found(world["admin"], sort="due")[-1] == "Book the van service"

    def test_priority_is_most_urgent_first(self, world):
        assert found(world["admin"], sort="priority")[0] == "Book the van service"

    def test_title_is_alphabetical_whatever_the_case(self, world):
        assert found(world["admin"], sort="title") == [
            "Book the van service",
            "Chase the Harbour Lane invoice",
            "Harbour Lane photo shoot",
        ]

    def test_recently_changed_is_newest_first(self, world):
        from app.services.tasks import touch

        touch(world["his"])
        db.session.commit()
        assert found(world["admin"], sort="updated")[0] == "Harbour Lane photo shoot"


# ---- Odds and ends --------------------------------------------------------


class TestTheRest:
    def test_finished_work_can_be_left_out(self, world, signed_in):
        signed_in(world["maria"]).post(f"/api/tasks/{world['hers'].id}/start", json={})
        signed_in(world["maria"]).post(f"/api/tasks/{world['hers'].id}/complete", json={})
        assert "Chase the Harbour Lane invoice" not in found(world["maria"], include_done=False)

    def test_counting_does_not_fetch(self, world):
        assert search.count(search.search(world["admin"])) == 3

    def test_the_picker_offers_the_boards_you_can_see(self, world):
        names = [board.name for board in search.boards_for_picker(world["admin"])]
        assert names == ["Marketing", "Operations"]
