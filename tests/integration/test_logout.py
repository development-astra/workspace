"""Logging out with work in hand (specification section 4.5).

Specification tests 8, 9 and 14:

    8.  Logging out with notes stores them, and hands over every open task.
    9.  Logging out without notes creates the system note with the correct
        email and WhatsApp link.
    14. If one task fails during logout, nothing changes and the member
        stays logged in.

Section 4.5 is unusually firm about two things, and both are easy to get
subtly wrong: "Log out without notes" is *always* available, because the
application must never trap someone at the end of their shift; and both
choices happen in one transaction, so a member can never end up logged out
with a task still locked to them.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from app.models import EndReason, HandoverNote, NoteKind, TaskStatus, User, WorkSession
from app.services import handover
from tests.factories import make_admin, make_board, make_member, make_task

DONE = "Rang them twice and left a message with reception."
NOT_DONE = "No purchase order number yet. Try again after nine."
OTHER_DONE = "Counted the back shelf."
OTHER_NOT_DONE = "The chiller still needs doing."


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
    board = make_board(name="Operations", actor=admin)
    first = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    second = make_task(
        board=board, title="Restock the counter", assignees=[maria, sam], actor=admin
    )
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "board": board,
        "first": first,
        "second": second,
    }


def notes_for(task_id: int) -> list[HandoverNote]:
    return list(
        db.session.scalars(
            db.select(HandoverNote).where(HandoverNote.task_id == task_id).order_by(HandoverNote.id)
        )
    )


def open_sessions_of(user_id: int) -> list[WorkSession]:
    return list(
        db.session.scalars(
            db.select(WorkSession).where(
                WorkSession.user_id == user_id, WorkSession.ended_at.is_(None)
            )
        )
    )


def start(client, task_id: int) -> None:
    assert client.post(f"/api/tasks/{task_id}/start", json={}).status_code == 200


def still_signed_in(client) -> bool:
    """A signed-out client is sent to the login page by any real screen."""
    return client.get("/boards").status_code == 200


# ---- The simple case (section 4.5, point 1) ------------------------------


def test_with_nothing_in_hand_logging_out_is_immediate(signed_in, world):
    client = signed_in(world["maria"])
    page = client.get("/logout").get_data(as_text=True)
    assert "Before you go" not in page

    response = client.post("/logout")
    assert response.status_code == 302
    assert not still_signed_in(client)


# ---- The "Before you go" page (section 4.5, point 2) ---------------------


def test_the_page_lists_every_open_task(signed_in, world):
    client = signed_in(world["maria"])
    start(client, world["first"].id)
    start(client, world["second"].id)

    page = client.get("/logout").get_data(as_text=True)
    assert "Before you go" in page
    assert "Chase the invoice" in page
    assert "Restock the counter" in page
    assert f'name="done-{world["first"].id}"' in page
    assert f'name="not_done-{world["second"].id}"' in page


def test_the_page_is_filled_from_the_draft(signed_in, world):
    client = signed_in(world["maria"])
    start(client, world["first"].id)
    client.put(
        f"/api/tasks/{world['first'].id}/handover-draft",
        json={"done": DONE, "not_done": ""},
    )

    page = client.get("/logout").get_data(as_text=True)
    assert DONE in page


def test_leaving_without_notes_is_always_offered(signed_in, world):
    """Section 4.5, point 4: it never traps the member in the application."""
    client = signed_in(world["maria"])
    start(client, world["first"].id)

    page = client.get("/logout").get_data(as_text=True)
    assert 'value="without-notes"' in page


# ---- Specification test 8 ------------------------------------------------


def test_logging_out_with_notes_stores_them_and_hands_over(signed_in, world):
    client = signed_in(world["maria"])
    first, second = world["first"], world["second"]
    start(client, first.id)
    start(client, second.id)

    response = client.post(
        "/logout",
        data={
            "choice": "with-notes",
            f"done-{first.id}": DONE,
            f"not_done-{first.id}": NOT_DONE,
            f"done-{second.id}": OTHER_DONE,
            f"not_done-{second.id}": OTHER_NOT_DONE,
        },
    )
    assert response.status_code == 302
    assert not still_signed_in(client)

    db.session.expire_all()
    assert open_sessions_of(world["maria"].id) == []

    for task, done, not_done in (
        (first, DONE, NOT_DONE),
        (second, OTHER_DONE, OTHER_NOT_DONE),
    ):
        notes = notes_for(task.id)
        assert len(notes) == 1, task.title
        assert notes[0].kind == NoteKind.WRITTEN.value
        assert notes[0].reason == EndReason.LOGOUT.value
        assert notes[0].done_text == done
        assert notes[0].not_done_text == not_done
        # Sam is the other assignee, so both tasks are open to him.
        assert task.status == TaskStatus.WAITING.value
        assert task.reserved_for_id is None


def test_saving_notes_needs_both_fields_for_every_task(signed_in, world):
    """Section 4.5, point 3."""
    client = signed_in(world["maria"])
    first, second = world["first"], world["second"]
    start(client, first.id)
    start(client, second.id)

    response = client.post(
        "/logout",
        data={
            "choice": "with-notes",
            f"done-{first.id}": DONE,
            f"not_done-{first.id}": NOT_DONE,
            f"done-{second.id}": OTHER_DONE,
            f"not_done-{second.id}": "   ",
        },
    )
    assert response.status_code == 200
    assert "Restock the counter" in response.get_data(as_text=True)

    db.session.expire_all()
    assert len(open_sessions_of(world["maria"].id)) == 2, "nothing was ended"
    assert notes_for(first.id) == []
    assert still_signed_in(client)


# ---- Specification test 9 ------------------------------------------------


def test_logging_out_without_notes_writes_the_system_note(signed_in, world):
    client = signed_in(world["maria"])
    first = world["first"]
    start(client, first.id)

    response = client.post("/logout", data={"choice": "without-notes"})
    assert response.status_code == 302
    assert not still_signed_in(client)

    db.session.expire_all()
    notes = notes_for(first.id)
    assert len(notes) == 1
    note = notes[0]
    assert note.kind == NoteKind.SYSTEM.value
    assert note.reason == EndReason.LOGOUT.value
    assert note.contact_name == "Maria Santos"
    assert note.contact_email == "maria@example.test"
    assert note.contact_whatsapp == "+15550100111"

    assert (
        handover.system_sentence(note)
        == "Maria Santos logged out without leaving a handover note. "
        "Please contact them before continuing."
    )


def test_the_next_person_sees_the_right_links(signed_in, world):
    """Section 4.8: mailto: for the address, wa.me for the number."""
    maria = signed_in(world["maria"])
    start(maria, world["first"].id)
    maria.post("/logout", data={"choice": "without-notes"})

    page = signed_in(world["sam"]).get(f"/tasks/{world['first'].id}").get_data(as_text=True)
    assert "mailto:maria@example.test" in page
    assert "https://wa.me/15550100111" in page
    assert "logged out without leaving a handover note" in page


def test_a_complete_draft_is_used_when_they_leave_without_notes(signed_in, world):
    """Section 4.8: marked "saved before leaving" rather than a system note."""
    client = signed_in(world["maria"])
    start(client, world["first"].id)
    client.put(
        f"/api/tasks/{world['first'].id}/handover-draft",
        json={"done": DONE, "not_done": NOT_DONE},
    )

    client.post("/logout", data={"choice": "without-notes"})
    db.session.expire_all()

    note = notes_for(world["first"].id)[0]
    assert note.kind == NoteKind.DRAFT.value
    assert note.done_text == DONE
    assert note.not_done_text == NOT_DONE


# ---- Assumption A5 -------------------------------------------------------


def test_logging_out_ends_the_login_on_every_device(signed_in, world):
    """Assumption A5, so a task cannot stay active on a forgotten tablet."""
    phone = signed_in(world["maria"])
    tablet = signed_in(world["maria"])
    start(phone, world["first"].id)

    assert still_signed_in(tablet)
    phone.post("/logout", data={"choice": "without-notes"})

    assert not still_signed_in(phone)
    assert not still_signed_in(tablet)


# ---- Specification test 14 -----------------------------------------------


def test_if_one_task_fails_nothing_changes_and_they_stay_logged_in(signed_in, world, monkeypatch):
    """One transaction, or none of it.

    The failure is forced on the *second* task, so a half-done logout would
    be visible: the first task's note would exist and its session would be
    closed. Neither may survive.
    """
    client = signed_in(world["maria"])
    first, second = world["first"], world["second"]
    start(client, first.id)
    start(client, second.id)

    real_write = handover._write_note
    calls = {"n": 0}

    def explode(**kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("the database went away mid-logout")
        return real_write(**kwargs)

    monkeypatch.setattr(handover, "_write_note", explode)

    response = client.post("/logout", data={"choice": "without-notes"})

    assert response.status_code == 200, "they are shown an error, not redirected"
    assert "could not" in response.get_data(as_text=True).lower()

    db.session.expire_all()
    assert still_signed_in(client), "a failed logout must leave them logged in"
    assert len(open_sessions_of(world["maria"].id)) == 2, "both tasks are still theirs"
    assert notes_for(first.id) == [], "the first task's note was rolled back too"
    assert notes_for(second.id) == []

    db.session.expire_all()
    assert first.status == TaskStatus.IN_PROGRESS.value
    assert second.status == TaskStatus.IN_PROGRESS.value


def test_a_failed_logout_does_not_sign_them_out_elsewhere(signed_in, world, monkeypatch):
    """The auth_version bump has to roll back with everything else."""
    client = signed_in(world["maria"])
    other_device = signed_in(world["maria"])
    start(client, world["first"].id)

    before = world["maria"].auth_version

    def explode(**kwargs):
        raise RuntimeError("the database went away mid-logout")

    monkeypatch.setattr(handover, "_write_note", explode)
    client.post("/logout", data={"choice": "without-notes"})

    db.session.expire_all()
    assert db.session.get(User, world["maria"].id).auth_version == before
    assert still_signed_in(other_device)


# ---- A session that was already overdue -----------------------------------


def test_an_overdue_session_is_recorded_as_a_shift_end_not_a_logout(signed_in, world):
    """Section 4.6: the lock is never stale, whoever notices it.

    Logging out hours after a shift finished must not pretend the member was
    still working until the moment they pressed the button.
    """
    from datetime import UTC, datetime, timedelta

    client = signed_in(world["maria"])
    start(client, world["first"].id)

    session = db.session.scalar(
        db.select(WorkSession).where(
            WorkSession.task_id == world["first"].id, WorkSession.ended_at.is_(None)
        )
    )
    ended = datetime.now(UTC) - timedelta(hours=3)
    session.auto_handover_at = ended
    db.session.commit()

    client.post("/logout", data={"choice": "without-notes"})
    db.session.expire_all()

    finished = db.session.get(WorkSession, session.id)
    assert finished.end_reason == EndReason.SHIFT_END.value
    assert finished.ended_at == ended
    assert len(notes_for(world["first"].id)) == 1
