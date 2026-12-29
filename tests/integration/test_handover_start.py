"""Starting work, and the lock that makes it mean something.

Specification tests 3, 4 and 5:

    3. A locked-out assignee can read the task, and every attempt to change
       it returns 409.
    4. Two simultaneous starts on separate database connections give one
       success and one 409.
    5. Only the reserved person can start a reserved task.

Test 4 is the reason section 2 forbids SQLite. It runs the second start in
its own thread with its own application context, which is its own database
connection, because that is the only way to prove `SELECT ... FOR UPDATE`
and the partial unique index are doing the work rather than Python.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, time, timedelta

import pytest

from app.extensions import db
from app.models import EndReason, Shift, TaskStatus, WorkSession
from app.services import handover
from tests.factories import make_admin, make_board, make_member, make_task

# A Monday, inside the 09:00-17:00 shift the factory gives members.
NOW = datetime(2026, 3, 2, 10, 0, tzinfo=UTC)


@pytest.fixture()
def world(db_session):
    admin = make_admin(email="admin@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {"admin": admin, "maria": maria, "sam": sam, "board": board, "task": task}


def open_session(task_id: int) -> WorkSession | None:
    return db.session.scalar(
        db.select(WorkSession).where(WorkSession.task_id == task_id, WorkSession.ended_at.is_(None))
    )


# ---- Starting ------------------------------------------------------------


def test_an_assignee_can_start_a_task(world):
    session = handover.start_task(world["task"].id, world["maria"].id, now=NOW)
    db.session.commit()

    assert world["task"].status == TaskStatus.IN_PROGRESS.value
    assert session.user_id == world["maria"].id
    assert session.started_at == NOW
    # Inside the Monday 09:00-17:00 shift, so it runs to the end of it.
    assert session.auto_handover_at == datetime(2026, 3, 2, 17, 0, tzinfo=UTC)


def test_starting_clears_a_reservation(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang them twice.",
        not_done="No purchase order yet.",
        now=NOW,
    )
    db.session.commit()
    assert task.reserved_for_id == world["sam"].id

    handover.start_task(task.id, world["sam"].id, now=NOW + timedelta(minutes=5))
    db.session.commit()
    assert task.reserved_for_id is None
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_a_stranger_cannot_start_a_task(world, db_session):
    outsider = make_member(name="Outsider", email="outsider@example.test")
    db.session.commit()
    with pytest.raises(handover.Conflict):
        handover.start_task(world["task"].id, outsider.id, now=NOW)


def test_an_admin_cannot_start_a_task(world):
    """Assumption A1: admins manage the work rather than take it."""
    with pytest.raises(handover.Conflict):
        handover.start_task(world["task"].id, world["admin"].id, now=NOW)


def test_a_done_task_cannot_be_started(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.complete_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict):
        handover.start_task(task.id, world["sam"].id, now=NOW)


def test_starting_off_shift_is_allowed_and_limited(world, db_session):
    """Assumption A6: four hours, then it hands over."""
    sunday = datetime(2026, 3, 8, 10, 0, tzinfo=UTC)
    session = handover.start_task(world["task"].id, world["maria"].id, now=sunday)
    db.session.commit()
    assert session.auto_handover_at == sunday + timedelta(hours=4)


def test_a_member_may_hold_several_tasks_at_once(world, db_session):
    """Assumption A4."""
    second = make_task(
        board=world["board"], title="Second", assignees=[world["maria"]], actor=world["admin"]
    )
    db.session.commit()

    handover.start_task(world["task"].id, world["maria"].id, now=NOW)
    handover.start_task(second.id, world["maria"].id, now=NOW)
    db.session.commit()

    assert world["task"].status == TaskStatus.IN_PROGRESS.value
    assert second.status == TaskStatus.IN_PROGRESS.value


# ---- Specification test 5 ------------------------------------------------


def test_only_the_reserved_person_can_start_a_reserved_task(world, db_session):
    task = world["task"]
    third = make_member(name="Third", email="third@example.test")
    db.session.add_all([])
    db.session.commit()
    from app.models import TaskAssignee

    db.session.add(TaskAssignee(task_id=task.id, user_id=third.id, assigned_by=world["admin"].id))
    db.session.commit()

    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang them twice.",
        not_done="No purchase order yet.",
        now=NOW,
    )
    db.session.commit()

    later = NOW + timedelta(minutes=5)
    with pytest.raises(handover.Conflict, match="Sam Okoro"):
        handover.start_task(task.id, third.id, now=later)

    handover.start_task(task.id, world["sam"].id, now=later)
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_an_admin_can_open_a_reserved_task_to_everyone(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang them twice.",
        not_done="No purchase order yet.",
        now=NOW,
    )
    db.session.commit()

    handover.open_to_all(task.id, world["admin"].id, now=NOW)
    db.session.commit()

    assert task.reserved_for_id is None
    handover.start_task(task.id, world["maria"].id, now=NOW + timedelta(minutes=5))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


# ---- Specification test 3 ------------------------------------------------


def test_a_locked_out_assignee_can_read_but_not_change(signed_in, world):
    """The whole of test 3, through the real HTTP surface.

    Maria starts through the API rather than through the service, so the
    deadline is set from the same clock the routes read. Seeding a session
    with a made-up `now` would leave it already expired, and section 4.6
    would rightly clear the lock before Sam ever reached it.
    """
    task = world["task"]
    assert signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={}).status_code == 200

    sam = signed_in(world["sam"])

    # Reading is fine: the task is theirs, they simply cannot touch it.
    assert sam.get(f"/tasks/{task.id}").status_code == 200
    assert sam.get(f"/api/tasks/{task.id}").status_code == 200
    assert "Maria Santos" in sam.get(f"/tasks/{task.id}").get_data(as_text=True)

    for path, payload in (
        (f"/api/tasks/{task.id}/start", {}),
        (f"/api/tasks/{task.id}/complete", {}),
        (
            f"/api/tasks/{task.id}/handover",
            {"done": "a", "not_done": "b", "to_member_id": world["maria"].id},
        ),
    ):
        response = sam.post(path, json=payload)
        assert response.status_code == 409, (path, response.get_data(as_text=True))
        assert response.get_json()["error"]["code"] == "task_locked"

    db.session.expire_all()
    assert task.status == TaskStatus.IN_PROGRESS.value


def test_the_locked_message_names_the_worker(signed_in, world):
    task = world["task"]
    signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={})

    response = signed_in(world["sam"]).post(f"/api/tasks/{task.id}/start", json={})
    assert response.status_code == 409
    assert "Maria Santos" in response.get_json()["error"]["message"]


# ---- Specification test 4 ------------------------------------------------


def test_two_simultaneous_starts_give_one_winner(app, world):
    """Two real connections, released together, exactly one success.

    Each thread pushes its own application context, which is what gives it
    its own session and its own database connection. A barrier holds both
    until they are inside the service, so they genuinely race.
    """
    task_id = world["task"].id
    maria_id, sam_id = world["maria"].id, world["sam"].id

    ready = threading.Barrier(2, timeout=10)
    outcomes: dict[int, str] = {}
    lock = threading.Lock()

    def attempt(member_id: int) -> None:
        with app.app_context():
            try:
                ready.wait()
                handover.start_task(task_id, member_id, now=NOW)
                db.session.commit()
                result = "started"
            except handover.Conflict as exc:
                db.session.rollback()
                result = f"conflict: {exc}"
            except Exception as exc:
                db.session.rollback()
                result = f"error: {type(exc).__name__}: {exc}"
            finally:
                db.session.remove()
            with lock:
                outcomes[member_id] = result

    threads = [threading.Thread(target=attempt, args=(who,)) for who in (maria_id, sam_id)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    started = [who for who, result in outcomes.items() if result == "started"]
    refused = [result for result in outcomes.values() if result.startswith("conflict")]

    assert len(started) == 1, outcomes
    assert len(refused) == 1, outcomes

    db.session.expire_all()
    task = db.session.get(type(world["task"]), task_id)
    assert task.status == TaskStatus.IN_PROGRESS.value

    sessions = db.session.scalars(
        db.select(WorkSession).where(WorkSession.task_id == task_id)
    ).all()
    assert len(sessions) == 1, "a losing start must not leave a session behind"
    assert sessions[0].user_id == started[0]


def test_the_loser_is_told_who_won(app, world):
    """Section 4.3: "Maria started this task a moment ago.\""""
    handover.start_task(world["task"].id, world["maria"].id, now=NOW)
    db.session.commit()

    with pytest.raises(handover.Conflict) as caught:
        handover.start_task(world["task"].id, world["sam"].id, now=NOW)
    assert "Maria Santos" in str(caught.value)


def test_the_database_refuses_a_second_open_session_whatever_python_does(world):
    """The partial unique index, proved directly (section 5)."""
    from sqlalchemy.exc import IntegrityError

    handover.start_task(world["task"].id, world["maria"].id, now=NOW)
    db.session.commit()

    db.session.add(
        WorkSession(
            task_id=world["task"].id,
            user_id=world["sam"].id,
            started_at=NOW,
            auto_handover_at=NOW + timedelta(hours=1),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()


def test_an_ended_session_does_not_block_the_next_one(world):
    """The index is partial, so a task can be worked on many times."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    handover.hand_over(
        task.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang them twice.",
        not_done="No purchase order yet.",
        now=NOW,
    )
    db.session.commit()

    handover.start_task(task.id, world["sam"].id, now=NOW + timedelta(minutes=1))
    db.session.commit()

    sessions = db.session.scalars(
        db.select(WorkSession).where(WorkSession.task_id == task.id).order_by(WorkSession.id)
    ).all()
    assert len(sessions) == 2
    assert sessions[0].end_reason == EndReason.HANDED_OVER.value
    assert sessions[1].ended_at is None


# ---- The stale lock (section 4.6, last requirement) ----------------------


def test_opening_an_expired_task_settles_it_first(world, db_session):
    """A session expiring while the worker is down must not stay open.

    Section 4.6: "check for expiry before any read, start or edit of that
    task, so the lock is never stale."
    """
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    assert open_session(task.id) is not None

    after_the_shift = datetime(2026, 3, 2, 18, 0, tzinfo=UTC)
    handover.settle_if_due(task.id, now=after_the_shift)
    db.session.commit()
    db.session.expire_all()

    assert open_session(task.id) is None
    assert task.status == TaskStatus.WAITING.value
    # Recorded at the shift end, not at the later moment it was noticed.
    ended = db.session.scalar(db.select(WorkSession).where(WorkSession.task_id == task.id))
    assert ended.ended_at == datetime(2026, 3, 2, 17, 0, tzinfo=UTC)
    assert ended.end_reason == EndReason.SHIFT_END.value


def test_starting_a_task_whose_lock_has_expired_just_works(world):
    """The other assignee should not have to wait for a background worker."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    handover.start_task(task.id, world["sam"].id, now=datetime(2026, 3, 2, 18, tzinfo=UTC))
    db.session.commit()

    assert task.status == TaskStatus.IN_PROGRESS.value
    assert open_session(task.id).user_id == world["sam"].id


def test_an_unexpired_lock_is_left_alone(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    assert handover.settle_if_due(task.id, now=NOW + timedelta(hours=1)) is False
    db.session.commit()
    assert open_session(task.id) is not None


def test_editing_a_shift_moves_the_open_session(world, db_session):
    """Section 4.6: recalculate open sessions when an admin edits shifts."""
    task = world["task"]
    maria = world["maria"]
    session = handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()
    assert session.auto_handover_at == datetime(2026, 3, 2, 17, tzinfo=UTC)

    for shift in list(maria.shifts):
        db.session.delete(shift)
    db.session.add(Shift(user_id=maria.id, weekday=0, start_time=time(9), end_time=time(21)))
    db.session.commit()

    handover.recalculate_open_sessions(maria.id, now=NOW)
    db.session.commit()
    db.session.refresh(session)

    assert session.auto_handover_at == datetime(2026, 3, 2, 21, tzinfo=UTC)
