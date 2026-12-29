"""The task page while work is happening (sections 4.8, 7.4 and 12).

The page is where the handover is actually read, so these check the three
things that matter about it: the newest note is at the top until somebody
starts, the contact details are shown only to the people section 4.8 allows,
and the buttons offered match what section 4.2 would really permit.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models import TaskStatus, WorkSession
from app.services import handover
from tests.factories import make_admin, make_board, make_member, make_task

DONE = "Rang them twice and left a message."
NOT_DONE = "No purchase order number yet."


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
    outsider = make_member(name="Outsider", email="outsider@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "outsider": outsider,
        "board": board,
        "task": task,
    }


def page(client, task_id: int) -> str:
    response = client.get(f"/tasks/{task_id}")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def start_through_the_api(signed_in, person, task_id: int) -> None:
    """The routes read the real clock, so the start has to as well."""
    response = signed_in(person).post(f"/api/tasks/{task_id}/start", json={})
    assert response.status_code == 200, response.get_data(as_text=True)


def end_the_shift(task_id: int) -> None:
    """Move the deadline into the past, as a shift ending would.

    The pages read the real clock, so this is how a test says "their shift
    finished while nobody was looking" without waiting for one.
    """
    session = db.session.scalar(
        db.select(WorkSession).where(WorkSession.task_id == task_id, WorkSession.ended_at.is_(None))
    )
    session.auto_handover_at = datetime.now(UTC) - timedelta(minutes=1)
    db.session.commit()


# ---- Which buttons are offered -------------------------------------------


def test_an_assignee_is_offered_start(signed_in, world):
    body = page(signed_in(world["maria"]), world["task"].id)
    assert 'data-action="start"' in body
    assert 'data-action="complete"' not in body


def test_the_worker_is_offered_hand_over_and_complete(signed_in, world):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    body = page(signed_in(world["maria"]), task.id)
    assert 'data-action="open-handover"' in body
    assert 'data-action="complete"' in body
    assert 'data-action="start"' not in body
    assert "You are working on this" in body


def test_a_locked_out_assignee_is_offered_nothing(signed_in, world):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    body = page(signed_in(world["sam"]), task.id)
    assert "Maria Santos is working on this" in body
    assert 'data-action="start"' not in body
    assert 'data-action="open-handover"' not in body
    assert 'data-action="complete"' not in body


def test_an_admin_is_offered_release_but_not_start(signed_in, world):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    body = page(signed_in(world["admin"]), task.id)
    assert 'data-action="release"' in body
    assert 'data-action="start"' not in body, "assumption A1: admins do not take tasks"


def test_the_handover_picker_marks_who_is_on_shift(signed_in, world):
    """Section 4.4: each assignee marked "On shift" or "Off shift"."""
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    body = page(signed_in(world["maria"]), task.id)
    assert "Sam Okoro" in body
    assert ("On shift" in body) or ("Off shift" in body)
    assert "Maria Santos &middot;" not in body, "you cannot hand a task to yourself"


# ---- The note at the top (section 4.8) -----------------------------------


def test_a_written_note_is_shown_at_the_top(signed_in, world):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    response = signed_in(world["maria"]).post(
        f"/api/tasks/{task.id}/handover",
        json={"done": DONE, "not_done": NOT_DONE, "to_member_id": world["sam"].id},
    )
    assert response.status_code == 200, response.get_data(as_text=True)

    body = page(signed_in(world["sam"]), task.id)
    assert "Handover note from Maria Santos" in body
    assert DONE in body
    assert NOT_DONE in body
    assert "Ready for you" in body


def test_the_note_steps_aside_once_the_next_person_starts(signed_in, world):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)
    signed_in(world["maria"]).post(
        f"/api/tasks/{task.id}/handover",
        json={"done": DONE, "not_done": NOT_DONE, "to_member_id": world["sam"].id},
    )
    start_through_the_api(signed_in, world["sam"], task.id)

    body = page(signed_in(world["sam"]), task.id)
    assert "Handover note from" not in body
    assert DONE not in body


def test_a_system_note_says_what_to_do_about_it(signed_in, world, db_session):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    end_the_shift(task.id)

    body = page(signed_in(world["sam"]), task.id)
    assert "No handover note" in body
    assert "Maria Santos ended their shift without leaving a handover note" in body
    assert "Please contact them before continuing" in body


def test_contact_details_are_for_admins_and_assignees_only(signed_in, world, db_session):
    """Section 4.8, and section 12's rule about not leaking them."""
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    end_the_shift(task.id)

    for person in (world["sam"], world["admin"]):
        body = page(signed_in(person), task.id)
        assert "mailto:maria@example.test" in body
        assert "https://wa.me/15550100111" in body

    # An outsider cannot even reach the page, which is the stronger rule.
    assert signed_in(world["outsider"]).get(f"/tasks/{task.id}").status_code == 404


def test_the_board_card_does_not_carry_contact_details(signed_in, world, db_session):
    """Section 4.8 limits who sees them; a card shows them to nobody."""
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    end_the_shift(task.id)

    body = signed_in(world["sam"]).get(f"/boards/{world['board'].id}").get_data(as_text=True)
    assert "wa.me" not in body
    assert "maria@example.test" not in body


# ---- Opening a stale task settles it (section 4.6) -----------------------


def test_opening_the_page_clears_an_expired_lock(signed_in, world, db_session):
    task = world["task"]
    start_through_the_api(signed_in, world["maria"], task.id)

    end_the_shift(task.id)

    body = page(signed_in(world["sam"]), task.id)
    db.session.expire_all()

    assert task.status == TaskStatus.WAITING.value
    assert 'data-action="start"' in body, "Sam can take it now, with no worker running"


# ---- The whole round trip, through HTTP only -----------------------------


def test_a_handover_from_start_to_finish(signed_in, world):
    """Maria starts, hands to Sam with a note, Sam finishes it."""
    task = world["task"]
    maria = signed_in(world["maria"])
    sam = signed_in(world["sam"])

    assert maria.post(f"/api/tasks/{task.id}/start", json={}).status_code == 200

    # Sam is locked out while she has it.
    assert sam.post(f"/api/tasks/{task.id}/start", json={}).status_code == 409

    # She writes the note early, and it is kept.
    assert (
        maria.put(
            f"/api/tasks/{task.id}/handover-draft",
            json={"done": DONE, "not_done": ""},
        ).status_code
        == 200
    )
    assert DONE in page(maria, task.id)

    handed = maria.post(
        f"/api/tasks/{task.id}/handover",
        json={"done": DONE, "not_done": NOT_DONE, "to_member_id": world["sam"].id},
    )
    assert handed.status_code == 200
    assert handed.get_json()["task"]["status"] == TaskStatus.WAITING.value

    # Maria cannot take it straight back: it is Sam's now.
    assert maria.post(f"/api/tasks/{task.id}/start", json={}).status_code == 409

    assert sam.post(f"/api/tasks/{task.id}/start", json={}).status_code == 200
    finished = sam.post(f"/api/tasks/{task.id}/complete", json={})
    assert finished.status_code == 200
    assert finished.get_json()["task"]["status"] == TaskStatus.DONE.value

    db.session.expire_all()
    assert handover.system_sentence is not None  # the module is the one in use
    assert task.completed_by_id == world["sam"].id
