"""The handover note (specification section 4.8).

Specification tests 6, 7, 10, 11, 12 and 13:

    6.  A handover missing either note, or containing only spaces, is
        rejected and the task stays in progress.
    7.  A task cannot be handed to someone the admin did not assign.
    10. A complete draft is used when the member forgets. A partial draft is
        included in the system note.
    11. With three assignees, an automatic handover is open to the other two,
        and the first to start takes it.
    12. With one assignee, the task pauses, stays with them and notifies the
        admins.
    13. Changing a profile later does not change contact details in an old
        note.

Section 4.8 says every end of a session except completion creates exactly
one note. That "exactly one" is checked everywhere below, because a missing
note loses the work and a second note is a second story about it.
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
from app.services.notifications import Kind
from tests.factories import make_admin, make_board, make_member, make_task

NOW = datetime(2026, 3, 2, 10, 0, tzinfo=UTC)
SHIFT_END = datetime(2026, 3, 2, 17, 0, tzinfo=UTC)
AFTER = datetime(2026, 3, 2, 18, 0, tzinfo=UTC)

DONE = "Rang them twice and left a message with reception."
NOT_DONE = "No purchase order number yet. Try again after nine."


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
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


def notifications_of(kind: str) -> list[Notification]:
    return list(db.session.scalars(db.select(Notification).where(Notification.kind == kind)))


# ---- Specification test 6 ------------------------------------------------


@pytest.mark.parametrize(
    ("done", "not_done"),
    [
        ("", NOT_DONE),
        (DONE, ""),
        ("   ", NOT_DONE),
        (DONE, "  \n\t "),
        (None, NOT_DONE),
        (DONE, None),
        ("", ""),
    ],
    ids=[
        "no done",
        "no not-done",
        "spaces in done",
        "whitespace in not-done",
        "done missing",
        "not-done missing",
        "neither",
    ],
)
def test_a_handover_without_both_notes_is_rejected(world, done, not_done):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.NoteRequired):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=world["sam"].id,
            done=done,
            not_done=not_done,
            now=NOW,
        )
    db.session.rollback()
    db.session.expire_all()

    assert task.status == TaskStatus.IN_PROGRESS.value, "the task must stay in progress"
    assert notes_for(task.id) == []
    assert (
        db.session.scalar(db.select(WorkSession).where(WorkSession.task_id == task.id)).ended_at
        is None
    )


def test_a_note_longer_than_four_thousand_characters_is_rejected(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.NoteRequired):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=world["sam"].id,
            done="x" * 4001,
            not_done=NOT_DONE,
            now=NOW,
        )


def test_a_good_handover_is_recorded_once(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    note = handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done=f"  {DONE}  ",
        not_done=NOT_DONE,
        now=NOW,
    )
    db.session.commit()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id == world["sam"].id

    assert len(notes_for(task.id)) == 1
    assert note.kind == NoteKind.WRITTEN.value
    assert note.reason == EndReason.HANDED_OVER.value
    assert note.done_text == DONE, "the text is trimmed but not otherwise touched"
    assert note.not_done_text == NOT_DONE
    assert note.to_user_id == world["sam"].id

    session = db.session.scalar(db.select(WorkSession).where(WorkSession.task_id == task.id))
    assert session.ended_at == NOW
    assert session.end_reason == EndReason.HANDED_OVER.value


def test_the_chosen_person_is_notified(world):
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

    told = notifications_of(Kind.HANDED_OVER)
    assert [row.user_id for row in told] == [world["sam"].id]


# ---- Specification test 7 ------------------------------------------------


def test_a_task_cannot_be_handed_to_someone_who_is_not_an_assignee(world, db_session):
    outsider = make_member(name="Outsider", email="outsider@example.test")
    db.session.commit()

    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=outsider.id,
            done=DONE,
            not_done=NOT_DONE,
            now=NOW,
        )
    db.session.rollback()
    db.session.expire_all()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_a_task_cannot_be_handed_to_an_admin(world):
    """Assumption A1 again: an admin is never an assignee."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=world["admin"].id,
            done=DONE,
            not_done=NOT_DONE,
            now=NOW,
        )


def test_a_task_cannot_be_handed_to_a_deactivated_assignee(world, db_session):
    task = world["task"]
    world["sam"].is_active = False
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=world["sam"].id,
            done=DONE,
            not_done=NOT_DONE,
            now=NOW,
        )


def test_a_worker_cannot_hand_a_task_to_themselves(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.hand_over(
            task.id,
            world["maria"].id,
            to_member_id=world["maria"].id,
            done=DONE,
            not_done=NOT_DONE,
            now=NOW,
        )


def test_only_the_worker_can_hand_the_task_over(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.hand_over(
            task.id,
            world["sam"].id,
            to_member_id=world["maria"].id,
            done=DONE,
            not_done=NOT_DONE,
            now=NOW,
        )


# ---- Section 4.9 and specification test 12 -------------------------------


def test_a_sole_assignee_stopping_pauses_the_task(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    note = handover.stop_as_sole_assignee(task.id, maria.id, done=DONE, not_done=NOT_DONE, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.PAUSED.value
    assert task.reserved_for_id is None
    assert note.reason == EndReason.STOPPED.value
    assert note.kind == NoteKind.WRITTEN.value
    assert len(notes_for(task.id)) == 1

    # Section 4.9: all active admins are told.
    assert [row.user_id for row in notifications_of(Kind.PAUSED)] == [admin.id]


def test_a_paused_task_can_be_resumed_by_its_sole_assignee(db_session):
    admin = make_admin(email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    handover.stop_as_sole_assignee(task.id, maria.id, done=DONE, not_done=NOT_DONE, now=NOW)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW + timedelta(minutes=30))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_stopping_is_refused_when_someone_else_could_take_it(world):
    """Section 4.2 offers Stop only to a sole assignee."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.stop_as_sole_assignee(
            task.id, world["maria"].id, done=DONE, not_done=NOT_DONE, now=NOW
        )


def test_an_automatic_handover_with_one_assignee_pauses_and_tells_the_admins(db_session):
    """Specification test 12."""
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    other_admin = make_admin(name="Omar Diaz", email="omar@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Alone", assignees=[maria], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()

    assert handover.expire_due_sessions(now=AFTER) == 1
    db.session.commit()
    db.session.expire_all()

    assert task.status == TaskStatus.PAUSED.value
    assert task.reserved_for_id is None

    notes = notes_for(task.id)
    assert len(notes) == 1
    assert notes[0].kind == NoteKind.SYSTEM.value
    assert notes[0].reason == EndReason.SHIFT_END.value

    told = {row.user_id for row in notifications_of(Kind.PAUSED)}
    assert told == {admin.id, other_admin.id}


# ---- Specification test 11 -----------------------------------------------


def test_three_assignees_an_automatic_handover_opens_to_the_other_two(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    dani = make_member(name="Dani Fiore", email="dani@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Shared", assignees=[maria, sam, dani], actor=admin)
    db.session.commit()

    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()
    db.session.expire_all()

    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id is None, "an automatic handover is open to all of them"

    # Assumption A8: only the remaining assignees are told, plus the admins.
    told = {row.user_id for row in notifications_of(Kind.AUTO_HANDOVER)}
    assert told == {sam.id, dani.id, admin.id}

    # The first to start takes it.
    handover.start_task(task.id, dani.id, now=AFTER + timedelta(minutes=1))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value

    with pytest.raises(handover.Conflict):
        handover.start_task(task.id, sam.id, now=AFTER + timedelta(minutes=2))


# ---- Specification test 10 -----------------------------------------------


def test_a_complete_draft_is_used_when_the_member_forgets(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.save_draft(task.id, world["maria"].id, done=DONE, not_done=NOT_DONE, now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    notes = notes_for(task.id)
    assert len(notes) == 1
    assert notes[0].kind == NoteKind.DRAFT.value, "marked Saved before leaving"
    assert notes[0].done_text == DONE
    assert notes[0].not_done_text == NOT_DONE


def test_a_partial_draft_is_included_in_the_system_note(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.save_draft(task.id, world["maria"].id, done=DONE, not_done="", now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    notes = notes_for(task.id)
    assert len(notes) == 1
    assert notes[0].kind == NoteKind.SYSTEM.value
    assert notes[0].done_text == DONE, "the half they did write is kept"
    assert notes[0].not_done_text is None


def test_a_draft_of_only_spaces_counts_as_nothing(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.save_draft(task.id, world["maria"].id, done="   ", not_done="\n\n", now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    notes = notes_for(task.id)
    assert notes[0].kind == NoteKind.SYSTEM.value
    assert notes[0].done_text is None
    assert notes[0].not_done_text is None


def test_a_draft_belongs_to_the_worker_alone(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.save_draft(task.id, world["sam"].id, done=DONE, not_done=NOT_DONE, now=NOW)


# ---- The system note (section 4.8) ---------------------------------------


def test_the_system_note_carries_the_contact_details(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    note = notes_for(task.id)[0]
    assert note.contact_name == "Maria Santos"
    assert note.contact_email == "maria@example.test"
    assert note.contact_whatsapp == "+15550100111"
    assert note.kind == NoteKind.SYSTEM.value


@pytest.mark.parametrize(
    ("reason", "phrase"),
    [
        (EndReason.LOGOUT.value, "logged out"),
        (EndReason.SHIFT_END.value, "ended their shift"),
        (EndReason.ADMIN_RELEASE.value, "was released from this task"),
    ],
)
def test_the_system_sentence_matches_the_specification(reason, phrase):
    note = HandoverNote(
        kind=NoteKind.SYSTEM.value,
        reason=reason,
        contact_name="Maria Santos",
        contact_email="maria@example.test",
        contact_whatsapp="+15550100111",
    )
    sentence = handover.system_sentence(note)
    assert sentence == (
        f"Maria Santos {phrase} without leaving a handover note. "
        "Please contact them before continuing."
    )


def test_the_whatsapp_link_is_digits_only():
    """Section 4.8: https://wa.me/{digits only}.

    Stored numbers are always E.164, because `ck_users_whatsapp_e164` says
    so, which is why the plus is all there is to strip.
    """
    assert handover.whatsapp_link("+15550100111") == "https://wa.me/15550100111"
    assert handover.whatsapp_link("+442079460999") == "https://wa.me/442079460999"


def test_the_email_link_is_a_mailto():
    assert handover.mailto_link("maria@example.test") == "mailto:maria@example.test"


# ---- Specification test 13 -----------------------------------------------


def test_changing_a_profile_later_does_not_change_an_old_note(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    maria = world["maria"]
    maria.name = "Maria Santos-Reyes"
    maria.email = "maria.reyes@example.test"
    maria.whatsapp = "+15550100999"
    db.session.commit()
    db.session.expire_all()

    note = notes_for(task.id)[0]
    assert note.contact_name == "Maria Santos"
    assert note.contact_email == "maria@example.test"
    assert note.contact_whatsapp == "+15550100111"


def test_a_written_note_also_keeps_the_details_of_the_day(world):
    """Not only system notes: whoever reads it later needs the right number."""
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

    world["maria"].whatsapp = "+15550100999"
    db.session.commit()
    db.session.expire_all()

    assert notes_for(task.id)[0].contact_whatsapp == "+15550100111"


# ---- Completion ----------------------------------------------------------


def test_completing_leaves_no_handover_note(world):
    """Section 4.8: every end of a session *except completion*."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.DONE.value
    assert task.completed_at == NOW
    assert task.completed_by_id == world["maria"].id
    assert notes_for(task.id) == []

    session = db.session.scalar(db.select(WorkSession).where(WorkSession.task_id == task.id))
    assert session.end_reason == EndReason.COMPLETED.value


def test_an_admin_can_complete_someone_elses_work(world):
    """Section 4.7: completing as an admin ends the session without a note."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    assert task.status == TaskStatus.DONE.value
    assert task.completed_by_id == world["admin"].id
    assert notes_for(task.id) == []


def test_another_assignee_cannot_complete_someone_elses_work(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.complete_task(task.id, world["sam"].id, now=NOW)


def test_completing_tells_the_admins_and_the_other_assignees(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    told = {row.user_id for row in notifications_of(Kind.COMPLETED)}
    assert told == {world["admin"].id, world["sam"].id}


# ---- Exactly one note, whatever happens ----------------------------------


def test_every_ended_session_except_completion_has_exactly_one_note(world, db_session):
    """Section 4.8, checked over a whole life of a task."""
    task = world["task"]
    third = make_member(name="Dani Fiore", email="dani@example.test")
    db.session.add(TaskAssignee(task_id=task.id, user_id=third.id, assigned_by=world["admin"].id))
    db.session.commit()

    moment = NOW
    handover.start_task(task.id, world["maria"].id, now=moment)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done=DONE,
        not_done=NOT_DONE,
        now=moment,
    )
    db.session.commit()

    moment += timedelta(minutes=10)
    handover.start_task(task.id, world["sam"].id, now=moment)
    db.session.commit()
    handover.release_task(task.id, world["admin"].id, now=moment + timedelta(minutes=1))
    db.session.commit()

    moment += timedelta(minutes=20)
    handover.start_task(task.id, third.id, now=moment)
    db.session.commit()
    handover.expire_due_sessions(now=AFTER)
    db.session.commit()

    moment = AFTER + timedelta(minutes=5)
    handover.start_task(task.id, world["maria"].id, now=moment)
    handover.complete_task(task.id, world["maria"].id, now=moment)
    db.session.commit()

    sessions = db.session.scalars(
        db.select(WorkSession).where(WorkSession.task_id == task.id).order_by(WorkSession.id)
    ).all()
    notes = notes_for(task.id)

    assert len(sessions) == 4
    assert [session.end_reason for session in sessions] == [
        EndReason.HANDED_OVER.value,
        EndReason.ADMIN_RELEASE.value,
        EndReason.SHIFT_END.value,
        EndReason.COMPLETED.value,
    ]
    assert len(notes) == 3, "one per ended session, except the completion"
    assert {note.work_session_id for note in notes} == {session.id for session in sessions[:3]}
