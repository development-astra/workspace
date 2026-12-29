"""Database-level rules from section 5 that protect section 4.

These are constraints, not application logic: they must hold even if a future
bug tries to write a row that breaks them.
"""

from __future__ import annotations

from datetime import UTC, datetime, time

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Board, Role, Task, TaskStatus, User, WorkSession


def make_user(session, email="a@example.test", **kwargs):
    user = User(
        name=kwargs.pop("name", "Test Person"),
        email=email,
        whatsapp=kwargs.pop("whatsapp", "+15550100123"),
        role=kwargs.pop("role", Role.MEMBER.value),
        timezone=kwargs.pop("timezone", "UTC"),
        **kwargs,
    )
    session.add(user)
    session.flush()
    return user


def make_task(session, admin, **kwargs):
    board = Board(name="Board", created_by=admin.id)
    session.add(board)
    session.flush()
    task = Task(
        board_id=board.id,
        title=kwargs.pop("title", "A task"),
        created_by=admin.id,
        status=kwargs.pop("status", TaskStatus.TODO.value),
        **kwargs,
    )
    session.add(task)
    session.flush()
    return task


class TestUsers:
    def test_email_must_be_lower_case(self, db_session):
        with pytest.raises(IntegrityError):
            make_user(db_session, email="Mixed@Example.test")
            db_session.flush()

    def test_email_is_unique(self, db_session):
        make_user(db_session, email="same@example.test")
        db_session.flush()
        with pytest.raises(IntegrityError):
            make_user(db_session, email="same@example.test")
            db_session.flush()

    def test_whatsapp_must_be_e164(self, db_session):
        with pytest.raises(IntegrityError):
            make_user(db_session, email="b@example.test", whatsapp="0771 234 567")
            db_session.flush()

    def test_a_valid_e164_number_is_accepted(self, db_session):
        user = make_user(db_session, email="c@example.test", whatsapp="+447700900123")
        assert user.id is not None

    def test_role_is_restricted(self, db_session):
        with pytest.raises(IntegrityError):
            make_user(db_session, email="d@example.test", role="owner")
            db_session.flush()


class TestShifts:
    def test_weekday_is_restricted_to_monday_through_sunday(self, db_session):
        from app.models import Shift

        user = make_user(db_session, email="s@example.test")
        db_session.add(Shift(user_id=user.id, weekday=7, start_time=time(9), end_time=time(17)))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_an_overnight_shift_is_recognised(self, db_session):
        """Section 4.6: an end at or before the start finishes the next day."""
        from app.models import Shift

        user = make_user(db_session, email="n@example.test")
        shift = Shift(user_id=user.id, weekday=0, start_time=time(22), end_time=time(6))
        db_session.add(shift)
        db_session.flush()
        assert shift.crosses_midnight is True

    def test_a_daytime_shift_does_not_cross_midnight(self, db_session):
        from app.models import Shift

        user = make_user(db_session, email="day@example.test")
        shift = Shift(user_id=user.id, weekday=0, start_time=time(9), end_time=time(17))
        db_session.add(shift)
        db_session.flush()
        assert shift.crosses_midnight is False


class TestTasks:
    def test_status_is_restricted_to_the_five_in_section_4_1(self, db_session):
        admin = make_user(db_session, email="admin@example.test", role=Role.ADMIN.value)
        with pytest.raises(IntegrityError):
            make_task(db_session, admin, status="blocked")
            db_session.flush()

    def test_a_reservation_requires_the_waiting_status(self, db_session):
        """Section 5: reserved_for_id is null unless status is waiting."""
        admin = make_user(db_session, email="admin2@example.test", role=Role.ADMIN.value)
        member = make_user(db_session, email="m@example.test")
        with pytest.raises(IntegrityError):
            make_task(
                db_session,
                admin,
                status=TaskStatus.TODO.value,
                reserved_for_id=member.id,
            )
            db_session.flush()

    def test_a_waiting_task_may_be_reserved(self, db_session):
        admin = make_user(db_session, email="admin3@example.test", role=Role.ADMIN.value)
        member = make_user(db_session, email="m3@example.test")
        task = make_task(
            db_session,
            admin,
            status=TaskStatus.WAITING.value,
            reserved_for_id=member.id,
        )
        assert task.reserved_for_id == member.id

    def test_an_empty_title_is_refused(self, db_session):
        admin = make_user(db_session, email="admin4@example.test", role=Role.ADMIN.value)
        with pytest.raises(IntegrityError):
            make_task(db_session, admin, title="")
            db_session.flush()


class TestWorkSessions:
    """The partial unique index is what guarantees the lock (sections 4.3, 5)."""

    def test_only_one_open_session_per_task(self, db_session):
        admin = make_user(db_session, email="admin5@example.test", role=Role.ADMIN.value)
        first = make_user(db_session, email="first@example.test")
        second = make_user(db_session, email="second@example.test")
        task = make_task(db_session, admin, status=TaskStatus.IN_PROGRESS.value)
        now = datetime.now(UTC)

        db_session.add(
            WorkSession(
                task_id=task.id,
                user_id=first.id,
                started_at=now,
                auto_handover_at=now,
            )
        )
        db_session.flush()

        db_session.add(
            WorkSession(
                task_id=task.id,
                user_id=second.id,
                started_at=now,
                auto_handover_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_a_closed_session_frees_the_task_for_the_next_one(self, db_session):
        admin = make_user(db_session, email="admin6@example.test", role=Role.ADMIN.value)
        first = make_user(db_session, email="first6@example.test")
        second = make_user(db_session, email="second6@example.test")
        task = make_task(db_session, admin, status=TaskStatus.IN_PROGRESS.value)
        now = datetime.now(UTC)

        closed = WorkSession(
            task_id=task.id,
            user_id=first.id,
            started_at=now,
            auto_handover_at=now,
            ended_at=now,
            end_reason="handed_over",
        )
        db_session.add(closed)
        db_session.flush()

        db_session.add(
            WorkSession(
                task_id=task.id,
                user_id=second.id,
                started_at=now,
                auto_handover_at=now,
            )
        )
        db_session.flush()  # must not raise

    def test_an_end_time_requires_a_reason(self, db_session):
        admin = make_user(db_session, email="admin7@example.test", role=Role.ADMIN.value)
        member = make_user(db_session, email="m7@example.test")
        task = make_task(db_session, admin, status=TaskStatus.IN_PROGRESS.value)
        now = datetime.now(UTC)
        db_session.add(
            WorkSession(
                task_id=task.id,
                user_id=member.id,
                started_at=now,
                auto_handover_at=now,
                ended_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestNotifications:
    def test_a_dedupe_key_cannot_repeat(self, db_session):
        """Section 9: a retry must not create a duplicate."""
        from app.models import Notification

        user = make_user(db_session, email="note@example.test")
        db_session.add(Notification(user_id=user.id, kind="task_started", dedupe_key="k1", data={}))
        db_session.flush()
        db_session.add(Notification(user_id=user.id, kind="task_started", dedupe_key="k1", data={}))
        with pytest.raises(IntegrityError):
            db_session.flush()

    def test_a_null_dedupe_key_may_repeat(self, db_session):
        from app.models import Notification

        user = make_user(db_session, email="note2@example.test")
        db_session.add(Notification(user_id=user.id, kind="comment_added", data={}))
        db_session.add(Notification(user_id=user.id, kind="comment_added", data={}))
        db_session.flush()  # must not raise
