"""The handover feed (specification sections 3, 4.8 and 7.6).

Two rules, and both come from elsewhere rather than from the feed itself:
a person reads the notes on the tasks they can see, and the contact
details on a system note are for admins and that task's assignees. The
feed must not be a way around either.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.services import feed, handover
from tests.factories import make_admin, make_board, make_member, make_task

MONDAY = datetime(2026, 3, 9, 9, 0, tzinfo=UTC)


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    outsider = make_member(name="Outsider", email="outsider@example.test")
    ops = make_board(name="Operations", actor=admin)

    shared = make_task(
        board=ops, title="Shared", assignees=[maria, sam], actor=admin, position=1024
    )
    hers = make_task(board=ops, title="Hers alone", assignees=[maria], actor=admin, position=2048)
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "outsider": outsider,
        "ops": ops,
        "shared": shared,
        "hers": hers,
    }


def hand_over(world, at=MONDAY):
    """Maria writes a real note and hands the shared task to Sam."""
    handover.start_task(world["shared"].id, world["maria"].id, now=at)
    handover.hand_over(
        world["shared"].id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang Harbour Lane twice.",
        not_done="No purchase order number yet.",
        now=at,
    )
    db.session.commit()


def stop_alone(world, at=MONDAY):
    """Maria stops her own task, which pauses it with a note."""
    handover.start_task(world["hers"].id, world["maria"].id, now=at)
    handover.stop_as_sole_assignee(
        world["hers"].id,
        world["maria"].id,
        done="Opened the file.",
        not_done="Did not finish it.",
        now=at,
    )
    db.session.commit()


def system_note(world, key="shared", at=MONDAY):
    """An admin releases a task mid-flight, so nobody wrote a note.

    Section 4.8 calls what the application writes in that case a system
    note, which is the second of section 7.6's two filters.
    """
    handover.start_task(world[key].id, world["maria"].id, now=at)
    handover.release_task(world[key].id, world["admin"].id, now=at)
    db.session.commit()


def titles(rows) -> list[str]:
    return [row["task"].title for row in rows]


# ---- Who reads what -------------------------------------------------------


class TestWhoReadsWhat:
    def test_an_assignee_reads_the_note(self, world):
        hand_over(world)
        assert titles(feed.rows_for(world["sam"])) == ["Shared"]

    def test_an_admin_reads_everything(self, world):
        hand_over(world)
        stop_alone(world)
        assert sorted(titles(feed.rows_for(world["admin"]))) == ["Hers alone", "Shared"]

    def test_somebody_not_on_the_task_reads_nothing(self, world):
        hand_over(world)
        assert feed.rows_for(world["outsider"]) == []

    def test_a_member_sees_only_their_own_tasks_notes(self, world):
        hand_over(world)
        stop_alone(world)
        # Sam is on the shared task and not on Maria's.
        assert titles(feed.rows_for(world["sam"])) == ["Shared"]


# ---- What a line says -----------------------------------------------------


class TestWhatALineSays:
    def test_who_left_it_and_who_it_is_for(self, world):
        hand_over(world)
        row = feed.rows_for(world["admin"])[0]
        assert row["from_person"].name == "Maria Santos"
        assert row["to_person"].name == "Sam Okoro"

    def test_what_is_done_and_what_is_not(self, world):
        hand_over(world)
        note = feed.rows_for(world["admin"])[0]["note"]
        assert note.done_text == "Rang Harbour Lane twice."
        assert note.not_done_text == "No purchase order number yet."

    def test_a_note_for_nobody_in_particular_says_so(self, world):
        system_note(world)
        assert feed.rows_for(world["admin"])[0]["to_person"] is None

    def test_contacts_are_for_admins_and_assignees(self, world):
        system_note(world)
        assert feed.rows_for(world["admin"])[0]["may_see_contacts"] is True
        assert feed.rows_for(world["sam"])[0]["may_see_contacts"] is True

    def test_newest_first(self, world):
        stop_alone(world, at=MONDAY)
        hand_over(world, at=MONDAY.replace(hour=11))
        assert titles(feed.rows_for(world["admin"])) == ["Shared", "Hers alone"]


# ---- The two filters ------------------------------------------------------


class TestTheFilters:
    def test_section_7_6_names_exactly_these_two(self):
        assert [name for name, _ in feed.FILTERS] == ["waiting", "system"]

    def test_an_unknown_filter_is_simply_not_one(self):
        assert feed.clean_filters(["waiting", "sideways"]) == ["waiting"]
        assert feed.clean_filters(None) == []

    def test_waiting_for_pickup_keeps_only_what_is_waiting(self, world):
        hand_over(world)
        stop_alone(world)
        assert titles(feed.rows_for(world["admin"], filters=["waiting"])) == ["Shared"]

    def test_a_paused_task_is_not_waiting_for_pickup(self, world):
        stop_alone(world)
        assert feed.rows_for(world["admin"], filters=["waiting"]) == []

    def test_a_task_that_was_picked_up_drops_out(self, world):
        hand_over(world)
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY.replace(hour=12))
        db.session.commit()
        assert feed.rows_for(world["admin"], filters=["waiting"]) == []

    def test_system_notes_keeps_only_those(self, world):
        hand_over(world)
        assert feed.rows_for(world["admin"], filters=["system"]) == []

        system_note(world, key="hers")
        rows = feed.rows_for(world["admin"], filters=["system"])
        assert titles(rows) == ["Hers alone"]
        assert [row["note"].kind for row in rows] == ["system"]

    def test_both_filters_together_mean_both(self, world):
        system_note(world)
        rows = feed.rows_for(world["admin"], filters=["waiting", "system"])
        assert titles(rows) == ["Shared"]

        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY.replace(hour=12))
        db.session.commit()
        assert feed.rows_for(world["admin"], filters=["waiting", "system"]) == []
