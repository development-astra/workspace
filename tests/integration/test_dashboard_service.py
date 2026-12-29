"""What each person's dashboard is made of (specification section 7.2).

The lists themselves are the test: a member's dashboard answers "what am I
meant to be doing?", and an admin's answers "is anything stuck?". Section 3
still holds, so a member's dashboard never shows a task that is not theirs,
however interesting it is.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.extensions import db
from app.services import dashboard, handover
from tests.factories import make_admin, make_board, make_member, make_task

# A Tuesday, so a weekday-1 shift is today.
MONDAY = datetime(2026, 3, 9, 9, 0, tzinfo=UTC)
TUESDAY = datetime(2026, 3, 10, 9, 0, tzinfo=UTC)
TODAY = date(2026, 3, 10)


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(
        name="Maria Santos",
        email="maria@example.test",
        shifts=[(1, "08:00", "17:00")],  # Tuesday
    )
    sam = make_member(
        name="Sam Okoro",
        email="sam@example.test",
        shifts=[(0, "08:00", "17:00")],  # Monday
    )
    ops = make_board(name="Operations", actor=admin)

    hers = make_task(board=ops, title="Hers alone", assignees=[maria], actor=admin, position=1024)
    shared = make_task(
        board=ops, title="Shared", assignees=[maria, sam], actor=admin, position=2048
    )
    his = make_task(board=ops, title="His alone", assignees=[sam], actor=admin, position=3072)
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "ops": ops,
        "hers": hers,
        "shared": shared,
        "his": his,
    }


def titles(tasks) -> list[str]:
    return [task.title for task in tasks]


# ---- A member -------------------------------------------------------------


class TestWhatAMemberIsDoing:
    def test_working_on_is_what_they_hold(self, world):
        handover.start_task(world["shared"].id, world["maria"].id, now=TUESDAY)
        db.session.commit()
        assert titles(dashboard.working_on(world["maria"])) == ["Shared"]

    def test_somebody_elses_work_is_not_on_your_list(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        db.session.commit()
        assert dashboard.working_on(world["maria"]) == []

    def test_ready_is_what_you_could_pick_up(self, world):
        assert sorted(titles(dashboard.ready_for(world["maria"]))) == ["Hers alone", "Shared"]

    def test_never_somebody_elses_task(self, world):
        assert "His alone" not in titles(dashboard.ready_for(world["maria"]))

    def test_a_task_somebody_is_holding_is_not_ready(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        db.session.commit()
        assert titles(dashboard.ready_for(world["maria"])) == ["Hers alone"]

    def test_a_task_reserved_for_somebody_else_is_not_ready(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        handover.hand_over(
            world["shared"].id,
            world["sam"].id,
            to_member_id=world["maria"].id,
            done="Rang them.",
            not_done="No number yet.",
            now=MONDAY,
        )
        db.session.commit()
        # Reserved for Maria, so it is hers to pick up and not Sam's.
        assert "Shared" in titles(dashboard.ready_for(world["maria"]))
        assert "Shared" not in titles(dashboard.ready_for(world["sam"]))

    def test_what_is_reserved_for_you_comes_first(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        handover.hand_over(
            world["shared"].id,
            world["sam"].id,
            to_member_id=world["maria"].id,
            done="Rang them.",
            not_done="No number yet.",
            now=MONDAY,
        )
        db.session.commit()
        assert titles(dashboard.ready_for(world["maria"]))[0] == "Shared"

    def test_a_finished_task_is_not_ready(self, world):
        handover.start_task(world["hers"].id, world["maria"].id, now=TUESDAY)
        handover.complete_task(world["hers"].id, world["maria"].id, now=TUESDAY)
        db.session.commit()
        assert "Hers alone" not in titles(dashboard.ready_for(world["maria"]))

    def test_due_soon_is_the_next_week(self, world):
        world["hers"].due_date = TODAY + timedelta(days=3)
        world["shared"].due_date = TODAY + timedelta(days=30)
        db.session.commit()
        assert titles(dashboard.due_soon(world["maria"], today=TODAY)) == ["Hers alone"]

    def test_overdue_work_is_due_soon_too(self, world):
        world["hers"].due_date = TODAY - timedelta(days=5)
        db.session.commit()
        assert titles(dashboard.due_soon(world["maria"], today=TODAY)) == ["Hers alone"]

    def test_a_finished_task_is_not_due(self, world):
        world["hers"].due_date = TODAY
        db.session.commit()
        handover.start_task(world["hers"].id, world["maria"].id, now=TUESDAY)
        handover.complete_task(world["hers"].id, world["maria"].id, now=TUESDAY)
        db.session.commit()
        assert dashboard.due_soon(world["maria"], today=TODAY) == []


class TestTheShiftLine:
    def test_it_says_the_shift_you_are_on(self, world):
        shift = dashboard.shift_today(world["maria"], now=TUESDAY)
        assert shift["now"] is True
        assert shift["end"].astimezone(UTC).hour == 17

    def test_and_the_next_one_when_you_are_off(self, world):
        shift = dashboard.shift_today(world["sam"], now=TUESDAY)
        assert shift["now"] is False
        assert shift["start"] is not None

    def test_somebody_with_no_shifts_has_nothing_to_say(self, db_session):
        nobody = make_member(name="No Shifts", email="noshifts@example.test", shifts=[])
        db.session.commit()
        shift = dashboard.shift_today(nobody, now=TUESDAY)
        assert shift["start"] is None


class TestTheEmptyState:
    def test_somebody_with_no_tasks_at_all(self, db_session):
        alone = make_member(name="Alone", email="alone@example.test")
        db.session.commit()
        assert dashboard.has_any_task(alone) is False

    def test_and_somebody_who_has_one(self, world):
        assert dashboard.has_any_task(world["maria"]) is True


# ---- An admin -------------------------------------------------------------


class TestWhatAnAdminWatches:
    def test_who_is_working_on_what(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        db.session.commit()
        rows = dashboard.in_flight()
        assert [(task.title, person.name) for task, person, _ in rows] == [("Shared", "Sam Okoro")]

    def test_handovers_nobody_has_picked_up(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        handover.hand_over(
            world["shared"].id,
            world["sam"].id,
            to_member_id=world["maria"].id,
            done="Rang them.",
            not_done="No number yet.",
            now=MONDAY,
        )
        db.session.commit()
        assert titles(dashboard.waiting_for_pickup()) == ["Shared"]

    def test_a_task_that_was_picked_up_is_no_longer_waiting(self, world):
        handover.start_task(world["shared"].id, world["sam"].id, now=MONDAY)
        handover.hand_over(
            world["shared"].id,
            world["sam"].id,
            to_member_id=world["maria"].id,
            done="Rang them.",
            not_done="No number yet.",
            now=MONDAY,
        )
        db.session.commit()
        handover.start_task(world["shared"].id, world["maria"].id, now=TUESDAY)
        db.session.commit()
        assert dashboard.waiting_for_pickup() == []

    def test_paused_tasks(self, world):
        handover.start_task(world["hers"].id, world["maria"].id, now=TUESDAY)
        handover.stop_as_sole_assignee(
            world["hers"].id,
            world["maria"].id,
            done="Rang them.",
            not_done="No number yet.",
            now=TUESDAY,
        )
        db.session.commit()
        assert titles(dashboard.paused()) == ["Hers alone"]

    def test_overdue_tasks(self, world):
        world["his"].due_date = TODAY - timedelta(days=1)
        world["hers"].due_date = TODAY
        db.session.commit()
        assert titles(dashboard.overdue(today=TODAY)) == ["His alone"]

    def test_members_on_shift_now(self, world):
        here = dashboard.on_shift(now=TUESDAY)
        assert [row["person"].name for row in here] == ["Maria Santos"]

    def test_admins_are_not_in_the_list_of_people_on_shift(self, world):
        # Assumption A1: admins run the board rather than take shifts.
        here = dashboard.on_shift(now=TUESDAY)
        assert "Priya Nair" not in [row["person"].name for row in here]

    def test_a_deactivated_member_is_not_on_shift(self, world):
        world["maria"].is_active = False
        db.session.commit()
        assert dashboard.on_shift(now=TUESDAY) == []

    def test_an_archived_task_is_on_none_of_the_lists(self, world):
        world["his"].due_date = TODAY - timedelta(days=1)
        world["his"].archived_at = TUESDAY
        db.session.commit()
        assert dashboard.overdue(today=TODAY) == []
