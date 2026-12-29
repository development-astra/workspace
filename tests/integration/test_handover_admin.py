"""Admin actions on a task (specification sections 4.7 and 4.10).

Specification tests 22 and 23:

    22. Release, reassign, removing the worker and deactivating a member each
        leave a valid status and one note.
    23. The last active admin cannot be removed. The previous worker cannot
        retake an automatically handed-over task until their next shift.

Section 4.7 asks for several of these to happen "in one transaction", which
is why removing an assignee and deactivating a person both go through the
handover service rather than editing rows and hoping.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models import (
    EndReason,
    HandoverNote,
    NoteKind,
    Notification,
    TaskAssignee,
    TaskStatus,
    WorkSession,
)
from app.services import handover
from app.services import people as people_service
from app.services import tasks as task_service
from app.services.notifications import Kind
from tests.factories import make_admin, make_board, make_member, make_task

NOW = datetime(2026, 3, 2, 10, 0, tzinfo=UTC)
AFTER = datetime(2026, 3, 2, 18, 0, tzinfo=UTC)
DONE = "Rang them twice."
NOT_DONE = "No purchase order yet."

VALID_STATUSES = {status.value for status in TaskStatus}


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {"admin": admin, "maria": maria, "sam": sam, "board": board, "task": task}


def notes_for(task_id: int) -> list[HandoverNote]:
    return list(
        db.session.scalars(
            db.select(HandoverNote).where(HandoverNote.task_id == task_id).order_by(HandoverNote.id)
        )
    )


def open_session(task_id: int) -> WorkSession | None:
    return db.session.scalar(
        db.select(WorkSession).where(WorkSession.task_id == task_id, WorkSession.ended_at.is_(None))
    )


def assert_settled(task, *, expected_notes: int) -> None:
    """Whatever the admin did, the task must be in a state a person can use."""
    db.session.expire_all()
    assert task.status in VALID_STATUSES
    assert open_session(task.id) is None, "no session may be left open"
    if task.status == TaskStatus.WAITING.value:
        pass  # A reservation is allowed here, and checked case by case.
    else:
        assert task.reserved_for_id is None, "only a waiting task may be reserved"
    assert len(notes_for(task.id)) == expected_notes


# ---- Specification test 22: release --------------------------------------


def test_release_opens_the_task_to_the_rest(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    note = handover.release_task(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id is None
    assert note.reason == EndReason.ADMIN_RELEASE.value
    assert note.kind == NoteKind.SYSTEM.value
    assert_settled(task, expected_notes=1)


def test_release_with_a_sole_assignee_pauses_instead(db_session):
    """Section 4.7: release opens it to the remaining assignees; there are none."""
    admin = make_admin(email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()
    handover.release_task(task.id, admin.id, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.PAUSED.value
    assert_settled(task, expected_notes=1)


def test_release_uses_a_complete_draft(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.save_draft(task.id, world["maria"].id, done=DONE, not_done=NOT_DONE, now=NOW)
    db.session.commit()

    note = handover.release_task(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    assert note.kind == NoteKind.DRAFT.value
    assert note.done_text == DONE


def test_release_tells_the_previous_worker_and_the_rest(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    handover.release_task(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    told = {
        row.user_id
        for row in db.session.scalars(
            db.select(Notification).where(Notification.kind == Kind.RELEASED)
        )
    }
    assert told == {world["maria"].id, world["sam"].id}


def test_release_needs_an_open_session(world):
    with pytest.raises(handover.Conflict):
        handover.release_task(world["task"].id, world["admin"].id, now=NOW)


def test_only_an_admin_can_release(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    with pytest.raises(handover.Conflict):
        handover.release_task(task.id, world["sam"].id, now=NOW)


# ---- Specification test 22: reassign -------------------------------------


def test_reassign_reserves_the_task_for_the_chosen_person(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    note = handover.release_task(task.id, world["admin"].id, to_member_id=world["sam"].id, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id == world["sam"].id
    assert note.to_user_id == world["sam"].id
    assert_settled(task, expected_notes=1)

    told = {
        row.user_id
        for row in db.session.scalars(
            db.select(Notification).where(Notification.kind == Kind.REASSIGNED)
        )
    }
    assert world["sam"].id in told


def test_reassign_refuses_someone_who_is_not_an_assignee(world, db_session):
    outsider = make_member(name="Outsider", email="outsider@example.test")
    db.session.commit()
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.release_task(task.id, world["admin"].id, to_member_id=outsider.id, now=NOW)


# ---- Specification test 22: removing the worker --------------------------


def test_removing_the_worker_releases_the_task_first(world):
    """Section 4.7, and all of it in one transaction."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    task_service.set_assignees(
        task,
        [world["sam"].id],
        actor=world["admin"],
        version=task.version,
        now=NOW,
    )
    db.session.commit()
    db.session.expire_all()

    assert [row.user_id for row in task.assignees] == [world["sam"].id]
    assert task.status == TaskStatus.WAITING.value
    assert_settled(task, expected_notes=1)
    assert notes_for(task.id)[0].reason == EndReason.ADMIN_RELEASE.value


def test_removing_a_person_who_holds_a_reservation_opens_the_task(world, db_session):
    task = world["task"]
    dani = make_member(name="Dani Fiore", email="dani@example.test")
    db.session.add(TaskAssignee(task_id=task.id, user_id=dani.id, assigned_by=world["admin"].id))
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done=DONE,
        not_done=NOT_DONE,
        now=NOW,
    )
    db.session.commit()
    assert task.reserved_for_id == world["sam"].id

    task_service.set_assignees(
        task,
        [world["maria"].id, dani.id],
        actor=world["admin"],
        version=task.version,
        now=NOW,
    )
    db.session.commit()
    db.session.expire_all()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id is None, "it opens to everyone left"


def test_adding_an_assignee_to_a_paused_task_opens_it(db_session):
    """Section 4.2: paused, add another assignee, becomes waiting and open."""
    admin = make_admin(email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    handover.stop_as_sole_assignee(task.id, maria.id, done=DONE, not_done=NOT_DONE, now=NOW)
    db.session.commit()
    assert task.status == TaskStatus.PAUSED.value

    task_service.set_assignees(task, [maria.id, sam.id], actor=admin, version=task.version, now=NOW)
    db.session.commit()
    db.session.expire_all()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id is None


def test_the_last_assignee_cannot_be_removed_from_unfinished_work(world):
    """Section 4.7: a task always has at least one active assignee."""
    task = world["task"]
    with pytest.raises(task_service.TaskError):
        task_service.set_assignees(task, [], actor=world["admin"], version=task.version, now=NOW)


def test_the_last_assignee_can_be_removed_once_the_task_is_done(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    task_service.set_assignees(task, [], actor=world["admin"], version=task.version, now=NOW)
    db.session.commit()
    assert task.assignees == []


# ---- Specification test 22: deactivating a member ------------------------


def test_deactivating_a_member_releases_their_open_tasks(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    people_service.deactivate(world["maria"], actor=world["admin"], now=NOW)
    db.session.commit()
    db.session.expire_all()

    assert world["maria"].is_active is False
    assert task.status == TaskStatus.WAITING.value
    assert_settled(task, expected_notes=1)
    assert notes_for(task.id)[0].reason == EndReason.ADMIN_RELEASE.value


def test_deactivating_a_sole_assignee_needs_a_replacement_first(db_session):
    """Section 4.7: ask the admin to choose a replacement."""
    admin = make_admin(email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    with pytest.raises(people_service.PeopleError, match="Alone"):
        people_service.deactivate(maria, actor=admin, now=NOW)
    db.session.rollback()
    db.session.expire_all()

    assert maria.is_active is True
    assert task.status == TaskStatus.TODO.value


def test_a_sole_assignee_of_a_finished_task_can_be_deactivated(db_session):
    admin = make_admin(email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    make_task(
        board=board,
        title="Alone",
        assignees=[maria],
        actor=admin,
        status=TaskStatus.DONE.value,
    )
    db.session.commit()

    people_service.deactivate(maria, actor=admin, now=NOW)
    db.session.commit()
    assert maria.is_active is False


def test_deactivating_leaves_one_note_per_released_task(world, db_session):
    second = make_task(
        board=world["board"],
        title="Second",
        assignees=[world["maria"], world["sam"]],
        actor=world["admin"],
    )
    db.session.commit()

    handover.start_task(world["task"].id, world["maria"].id, now=NOW)
    handover.start_task(second.id, world["maria"].id, now=NOW)
    db.session.commit()

    people_service.deactivate(world["maria"], actor=world["admin"], now=NOW)
    db.session.commit()

    assert_settled(world["task"], expected_notes=1)
    assert_settled(second, expected_notes=1)


# ---- Specification test 23: the last admin -------------------------------


def test_the_last_active_admin_cannot_be_deactivated(db_session):
    admin = make_admin(email="priya@example.test")
    make_member(name="Maria Santos", email="maria@example.test")
    db.session.commit()

    with pytest.raises(people_service.LastAdmin):
        people_service.deactivate(admin, actor=admin, now=NOW)
    db.session.rollback()
    db.session.expire_all()
    assert admin.is_active is True


def test_the_last_active_admin_cannot_be_demoted(db_session):
    admin = make_admin(email="priya@example.test")
    db.session.commit()

    with pytest.raises(people_service.LastAdmin):
        people_service.update_person(
            admin,
            name=admin.name,
            email=admin.email,
            whatsapp=admin.whatsapp,
            role="member",
            timezone=admin.timezone,
            shifts=[],
        )


def test_one_of_two_admins_can_go(db_session):
    first = make_admin(name="Priya Nair", email="priya@example.test")
    second = make_admin(name="Omar Diaz", email="omar@example.test")
    db.session.commit()

    people_service.deactivate(second, actor=first, now=NOW)
    db.session.commit()
    assert second.is_active is False


# ---- Specification test 23: the previous worker --------------------------


def test_the_previous_worker_cannot_retake_it_before_their_next_shift(world):
    """Assumption A8, the second half of specification test 23."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()
    db.session.expire_all()
    assert task.status == TaskStatus.WAITING.value

    # Same evening: Maria is off shift and has just handed this over.
    with pytest.raises(handover.Conflict, match="next shift"):
        handover.start_task(task.id, world["maria"].id, now=AFTER + timedelta(minutes=1))

    # Sam, who did not just leave, may take it at any time.
    handover.start_task(task.id, world["sam"].id, now=AFTER + timedelta(minutes=2))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_the_previous_worker_may_retake_it_on_their_next_shift(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    next_monday = datetime(2026, 3, 9, 10, 0, tzinfo=UTC)
    handover.start_task(task.id, world["maria"].id, now=next_monday)
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_an_admin_can_give_it_straight_back(world):
    """Section 4.10: unless an admin reserves the task for them."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    handover.reserve_for(task.id, world["admin"].id, to_member_id=world["maria"].id, now=AFTER)
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=AFTER + timedelta(minutes=1))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_a_sole_remaining_assignee_may_retake_it(world, db_session):
    """Section 4.10: unless they are now the only assignee."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    task_service.set_assignees(
        task, [world["maria"].id], actor=world["admin"], version=task.version, now=AFTER
    )
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=AFTER + timedelta(minutes=1))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_a_deliberate_handover_does_not_block_the_worker_later(world):
    """A8 is about automatic handovers. A deliberate one is a choice."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done=DONE,
        not_done=NOT_DONE,
        now=NOW,
    )
    db.session.commit()

    handover.open_to_all(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=NOW + timedelta(minutes=5))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


# ---- Reopening (section 4.2) ---------------------------------------------


def test_an_admin_can_reopen_a_finished_task(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    handover.reopen_task(task.id, world["admin"].id, now=AFTER)
    db.session.commit()

    assert task.status == TaskStatus.TODO.value
    assert task.completed_at is None
    assert task.completed_by_id is None


def test_a_member_cannot_reopen_a_finished_task(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.reopen_task(task.id, world["maria"].id, now=AFTER)


def test_reopening_an_unfinished_task_is_refused(world):
    with pytest.raises(handover.Conflict):
        handover.reopen_task(world["task"].id, world["admin"].id, now=NOW)
