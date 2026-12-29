"""The background worker (specification section 10).

Specification tests 17, 18, 19, 20 and 21:

    17. Closing the browser does nothing until the shift ends. The
        background worker then hands over.
    18. Two background workers running together create one note and one set
        of notifications.
    19. After an outage, overdue sessions are processed, and `ended_at`
        equals the shift end.
    20. An expired lock is cleared when someone opens the task, even with
        the background worker stopped.
    21. Editing a shift updates the member's open sessions.

Test 18 is the reason section 10 asks for `FOR UPDATE SKIP LOCKED` and for
every step to be safe to repeat: two copies of the worker overlap during
every deployment. It runs two real threads on two real connections, so a
duplicate note or a second notification would show up here rather than in
somebody's inbox.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, time, timedelta

import pytest

from app import worker
from app.extensions import db
from app.models import (
    EndReason,
    HandoverNote,
    Notification,
    Shift,
    TaskStatus,
    WorkSession,
)
from app.services import handover
from app.services.notifications import Kind
from tests.factories import make_admin, make_board, make_member, make_task

# A Monday, inside the 09:00-17:00 shift the factory gives members.
NOW = datetime(2026, 3, 2, 10, 0, tzinfo=UTC)
SHIFT_END = datetime(2026, 3, 2, 17, 0, tzinfo=UTC)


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


def session_for(task_id: int) -> WorkSession:
    return db.session.scalar(
        db.select(WorkSession).where(WorkSession.task_id == task_id).order_by(WorkSession.id)
    )


# ---- Specification test 17 -----------------------------------------------


def test_closing_the_browser_does_nothing_until_the_shift_ends(world):
    """Section 4.6: closing the browser is not a logout."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    # Four hours later, still on shift. Nobody has pressed anything.
    pass_one = worker.run_once(now=NOW + timedelta(hours=4))
    db.session.expire_all()

    assert pass_one.handed_over == 0
    assert task.status == TaskStatus.IN_PROGRESS.value
    assert session_for(task.id).ended_at is None
    assert notes_for(task.id) == []

    # Then the shift ends, and the worker hands it over.
    pass_two = worker.run_once(now=SHIFT_END + timedelta(seconds=30))
    db.session.expire_all()

    assert pass_two.handed_over == 1
    assert task.status == TaskStatus.WAITING.value
    assert task.reserved_for_id is None, "open to the other assignee"
    assert len(notes_for(task.id)) == 1


def test_the_other_assignee_can_pick_it_up_afterwards(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()
    worker.run_once(now=SHIFT_END + timedelta(seconds=30))

    handover.start_task(task.id, world["sam"].id, now=SHIFT_END + timedelta(minutes=5))
    db.session.commit()
    assert task.status == TaskStatus.IN_PROGRESS.value


# ---- Specification test 19 -----------------------------------------------


def test_after_an_outage_the_end_time_is_the_shift_end(world):
    """Section 10: record the scheduled shift end, not the processing time."""
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    # The worker was down for nine hours.
    much_later = SHIFT_END + timedelta(hours=9)
    assert worker.run_once(now=much_later).handed_over == 1
    db.session.commit()
    db.session.expire_all()

    finished = session_for(task.id)
    assert finished.ended_at == SHIFT_END, "not the moment it was noticed"
    assert finished.end_reason == EndReason.SHIFT_END.value


def test_a_backlog_is_worked_through(world, db_session):
    """One outage can leave many sessions due at once."""
    board, admin, maria = world["board"], world["admin"], world["maria"]
    tasks = [
        make_task(
            board=board,
            title=f"Task {index}",
            assignees=[maria, world["sam"]],
            actor=admin,
            position=1024 * (index + 1),
        )
        for index in range(5)
    ]
    db.session.commit()
    for task in tasks:
        handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()

    done = worker.run_once(now=SHIFT_END + timedelta(hours=2))
    db.session.expire_all()

    assert done.handed_over == 5, "the five started here; the fixture task was never started"
    for task in tasks:
        assert task.status == TaskStatus.WAITING.value
        assert len(notes_for(task.id)) == 1


def test_only_fifty_are_taken_at_a_time(world, db_session):
    """Section 10, step 1: up to 50 at a time, so one pass stays bounded."""
    board, admin, maria, sam = world["board"], world["admin"], world["maria"], world["sam"]
    for index in range(60):
        task = make_task(
            board=board,
            title=f"Task {index}",
            assignees=[maria, sam],
            actor=admin,
            position=1024 * (index + 2),
        )
        db.session.flush()
        handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()

    first = worker.run_once(now=SHIFT_END + timedelta(hours=1))
    assert first.handed_over == 50

    second = worker.run_once(now=SHIFT_END + timedelta(hours=1))
    assert second.handed_over == 10, "the remaining sixty minus fifty"


def test_one_failing_task_does_not_stop_the_rest(world, db_session, monkeypatch):
    """Section 10: one failed task is logged and skipped."""
    board, admin, maria, sam = world["board"], world["admin"], world["maria"], world["sam"]
    second = make_task(
        board=board, title="Second", assignees=[maria, sam], actor=admin, position=2048
    )
    db.session.commit()
    handover.start_task(world["task"].id, maria.id, now=NOW)
    handover.start_task(second.id, maria.id, now=NOW)
    db.session.commit()

    real = handover.expire_session
    calls = {"n": 0}

    def sometimes(session_id, *, now):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("that one went wrong")
        return real(session_id, now=now)

    monkeypatch.setattr(handover, "expire_session", sometimes)
    monkeypatch.setattr(worker.handover, "expire_session", sometimes)

    result = worker.run_once(now=SHIFT_END + timedelta(minutes=1))
    db.session.expire_all()

    assert result.handed_over == 1
    assert result.failed == 1
    # The one that failed is untouched and will be tried again next pass.
    assert len(notes_for(second.id)) + len(notes_for(world["task"].id)) == 1


# ---- Specification test 18 -----------------------------------------------


def test_two_workers_together_make_one_note_and_one_set_of_notifications(app, world):
    """Two copies overlap during every deployment. They must not duplicate.

    Each thread gets its own application context, and so its own connection,
    and both are held at a barrier until they are inside `run_once`.
    """
    task_id = world["task"].id
    handover.start_task(task_id, world["maria"].id, now=NOW)
    db.session.commit()

    moment = SHIFT_END + timedelta(minutes=1)
    ready = threading.Barrier(2, timeout=20)
    results: list = []
    lock = threading.Lock()

    def run() -> None:
        with app.app_context():
            try:
                ready.wait()
                outcome = worker.run_once(now=moment)
            except Exception as exc:
                outcome = exc
            finally:
                db.session.remove()
            with lock:
                results.append(outcome)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert all(not isinstance(result, Exception) for result in results), results
    assert sum(result.handed_over for result in results) == 1, results

    db.session.expire_all()
    assert len(notes_for(task_id)) == 1, "exactly one note, however many workers ran"

    told = db.session.scalars(
        db.select(Notification).where(
            Notification.task_id == task_id, Notification.kind == Kind.AUTO_HANDOVER
        )
    ).all()
    assert len(told) == len({(row.user_id, row.kind) for row in told}), "no duplicates"
    assert {row.user_id for row in told} == {world["sam"].id, world["admin"].id}

    sessions = db.session.scalars(
        db.select(WorkSession).where(WorkSession.task_id == task_id)
    ).all()
    assert len(sessions) == 1


def test_running_the_same_pass_twice_changes_nothing_the_second_time(world):
    """Section 10: make every step safe to repeat."""
    task_id = world["task"].id
    handover.start_task(task_id, world["maria"].id, now=NOW)
    db.session.commit()

    moment = SHIFT_END + timedelta(minutes=1)
    assert worker.run_once(now=moment).handed_over == 1
    assert worker.run_once(now=moment).handed_over == 0
    db.session.expire_all()
    assert len(notes_for(task_id)) == 1


# ---- Specification test 20 -----------------------------------------------


def test_an_expired_lock_clears_with_the_worker_stopped(signed_in, world):
    """Nobody should have to wait for a background process to do their job."""
    task = world["task"]
    maria = signed_in(world["maria"])
    assert maria.post(f"/api/tasks/{task.id}/start", json={}).status_code == 200

    # Their shift ends. The worker is not running at all.
    session = db.session.scalar(
        db.select(WorkSession).where(WorkSession.task_id == task.id, WorkSession.ended_at.is_(None))
    )
    ended = datetime.now(UTC) - timedelta(minutes=1)
    session.auto_handover_at = ended
    db.session.commit()

    sam = signed_in(world["sam"])
    page = sam.get(f"/tasks/{task.id}")
    assert page.status_code == 200

    db.session.expire_all()
    assert task.status == TaskStatus.WAITING.value
    assert session_for(task.id).ended_at == ended
    assert len(notes_for(task.id)) == 1

    # And he can take it straight away.
    assert sam.post(f"/api/tasks/{task.id}/start", json={}).status_code == 200


# ---- Specification test 21 -----------------------------------------------


def test_editing_a_shift_updates_the_open_session(signed_in, world, db_session):
    """Through the admin form, which is the only way it really happens."""
    task, maria = world["task"], world["maria"]
    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()
    assert session_for(task.id).auto_handover_at == SHIFT_END

    admin = signed_in(world["admin"])
    response = admin.post(
        f"/settings/people/{maria.id}",
        data={
            "name": maria.name,
            "email": maria.email,
            "whatsapp": maria.whatsapp,
            "role": "member",
            "timezone": maria.timezone,
            "shifts-0-weekday": "0",
            "shifts-0-start_time": "09:00",
            "shifts-0-end_time": "21:00",
        },
    )
    assert response.status_code == 302, response.get_data(as_text=True)

    db.session.expire_all()
    assert session_for(task.id).auto_handover_at == datetime(2026, 3, 2, 21, tzinfo=UTC)


def test_changing_the_time_zone_updates_the_open_session(world, db_session):
    from app.services import people as people_service
    from app.services.shifts import ShiftSpec

    task, maria = world["task"], world["maria"]
    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()
    assert session_for(task.id).auto_handover_at == SHIFT_END

    people_service.update_person(
        maria,
        name=maria.name,
        email=maria.email,
        whatsapp=maria.whatsapp,
        role="member",
        timezone="Europe/Lisbon",
        shifts=[ShiftSpec(0, time(9), time(17))],
        now=NOW,
    )
    db.session.commit()
    db.session.expire_all()

    # Lisbon is on UTC in March, so this one does not move; the point is
    # that the recalculation ran rather than being skipped.
    assert session_for(task.id).auto_handover_at == SHIFT_END

    people_service.update_person(
        maria,
        name=maria.name,
        email=maria.email,
        whatsapp=maria.whatsapp,
        role="member",
        timezone="Europe/Athens",
        shifts=[ShiftSpec(0, time(9), time(17))],
        now=NOW,
    )
    db.session.commit()
    db.session.expire_all()

    # Athens is two hours ahead in March: 17:00 there is 15:00 UTC.
    assert session_for(task.id).auto_handover_at == datetime(2026, 3, 2, 15, tzinfo=UTC)


def test_a_shortened_shift_that_has_already_passed_hands_over_at_once(world, db_session):
    """An admin cutting a shift short must not leave the lock hanging."""
    task, maria = world["task"], world["maria"]
    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()

    for shift in list(maria.shifts):
        db.session.delete(shift)
    db.session.add(Shift(user_id=maria.id, weekday=0, start_time=time(9), end_time=time(11)))
    db.session.commit()
    handover.recalculate_open_sessions(maria.id, now=NOW)
    db.session.commit()

    assert session_for(task.id).auto_handover_at == datetime(2026, 3, 2, 11, tzinfo=UTC)

    assert worker.run_once(now=datetime(2026, 3, 2, 12, tzinfo=UTC)).handed_over == 1
    db.session.expire_all()
    assert task.status == TaskStatus.WAITING.value


# ---- The fifteen-minute reminder (assumption A7) -------------------------


def test_the_worker_reminds_the_worker_before_the_shift_ends(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    # Twenty minutes to go: too early.
    assert worker.run_once(now=SHIFT_END - timedelta(minutes=20)).reminded == 0

    result = worker.run_once(now=SHIFT_END - timedelta(minutes=14))
    db.session.expire_all()

    assert result.reminded == 1
    told = db.session.scalars(
        db.select(Notification).where(Notification.kind == Kind.SHIFT_REMINDER)
    ).all()
    assert [row.user_id for row in told] == [world["maria"].id]
    assert session_for(task.id).reminded_at is not None


def test_a_reminder_is_sent_only_once(world):
    task = world["task"]
    handover.start_task(task.id, world["maria"].id, now=NOW)
    db.session.commit()

    worker.run_once(now=SHIFT_END - timedelta(minutes=14))
    worker.run_once(now=SHIFT_END - timedelta(minutes=10))
    worker.run_once(now=SHIFT_END - timedelta(minutes=5))
    db.session.expire_all()

    told = db.session.scalars(
        db.select(Notification).where(Notification.kind == Kind.SHIFT_REMINDER)
    ).all()
    assert len(told) == 1


def test_moving_the_deadline_earns_a_fresh_reminder(world, db_session):
    """The old reminder was about a time that is no longer the end."""
    task, maria = world["task"], world["maria"]
    handover.start_task(task.id, maria.id, now=NOW)
    db.session.commit()
    worker.run_once(now=SHIFT_END - timedelta(minutes=14))
    db.session.expire_all()
    assert session_for(task.id).reminded_at is not None

    for shift in list(maria.shifts):
        db.session.delete(shift)
    db.session.add(Shift(user_id=maria.id, weekday=0, start_time=time(9), end_time=time(21)))
    db.session.commit()
    handover.recalculate_open_sessions(maria.id, now=NOW)
    db.session.commit()
    db.session.expire_all()

    assert session_for(task.id).reminded_at is None


# ---- Stopping (section 10) -----------------------------------------------


def test_the_loop_stops_when_it_is_asked_to(app, world):
    """Section 10: on SIGTERM, finish the current transaction and exit."""
    stopping = worker.Stopping()
    passes = []

    def one_pass(*, now, limit=50):
        passes.append(now)
        if len(passes) == 3:
            stopping.stop()
        return worker.Pass(handed_over=0, reminded=0, failed=0)

    worker.run_forever(
        interval=0,
        stopping=stopping,
        run=one_pass,
        clock=lambda: datetime.now(UTC),
    )

    assert len(passes) == 3, "it finishes the pass it is in, then stops"


def test_the_wait_is_cut_short_when_a_stop_arrives(app):
    """A deployment does not wait thirty seconds for a tidy exit.

    PEP 475 means a signal wakes `time.sleep` and then goes back to sleep
    for the rest of it, so the wait has to be in slices with the flag read
    between them.
    """
    stopping = worker.Stopping()
    slept: list[float] = []

    def sleeper(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 2:
            stopping.stop()  # As a signal would, part way through the wait.

    def one_pass(*, now, limit=50):
        return worker.Pass()

    worker.run_forever(
        interval=30,
        stopping=stopping,
        run=one_pass,
        clock=lambda: datetime.now(UTC),
        sleep=sleeper,
    )

    assert max(slept) <= worker.SLICE_SECONDS
    assert sum(slept) < 30, "it stopped part way through the wait"


def test_every_stop_signal_the_platform_has_is_handled(app):
    """SIGTERM is what App Platform sends; the others are for a terminal."""
    import signal as signals

    asked: list[int] = []
    real = signals.signal

    def record(number, handler):
        asked.append(number)
        return real(number, handler) if number != getattr(signals, "SIGTERM", None) else None

    stopping = worker.Stopping()
    try:
        signals.signal = record
        stopping.listen()
    finally:
        signals.signal = real

    assert getattr(signals, "SIGTERM", None) in asked
    for name in ("SIGINT", "SIGBREAK"):
        if hasattr(signals, name):
            assert getattr(signals, name) in asked, name


def test_a_failing_pass_does_not_kill_the_loop(app, db_session):
    """A worker that dies on one bad pass stops handing anything over."""
    stopping = worker.Stopping()
    calls = {"n": 0}

    def one_pass(*, now, limit=50):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the database blinked")
        if calls["n"] == 3:
            stopping.stop()
        return worker.Pass(handed_over=0, reminded=0, failed=0)

    worker.run_forever(interval=0, stopping=stopping, run=one_pass, clock=lambda: datetime.now(UTC))

    assert calls["n"] == 3
