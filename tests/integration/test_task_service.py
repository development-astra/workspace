"""The task service: the rules that are not about who may act.

These go through the database because the positions, the version counter and
the assignment rows are all database state.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.extensions import db
from app.models import Task, TaskStatus
from app.services import tasks as task_service
from tests.factories import make_admin, make_board, make_label, make_member, make_task

NOW = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


@pytest.fixture()
def world(db_session):
    admin = make_admin(email="admin@example.test")
    maria = make_member(name="Maria", email="maria@example.test")
    sam = make_member(name="Sam", email="sam@example.test")
    board = make_board(name="Operations")
    db.session.commit()
    return {"admin": admin, "maria": maria, "sam": sam, "board": board}


def test_a_new_task_always_starts_in_to_do(world):
    task = task_service.create_task(
        board_id=world["board"].id,
        title="  Chase the invoice  ",
        assignee_ids=[world["maria"].id],
        actor=world["admin"],
        now=NOW,
    )
    db.session.commit()
    assert task.status == TaskStatus.TODO.value
    assert task.title == "Chase the invoice"
    assert task.version == 1


def test_a_task_needs_a_title(world):
    with pytest.raises(task_service.TaskError):
        task_service.create_task(
            board_id=world["board"].id,
            title="   ",
            assignee_ids=[world["maria"].id],
            actor=world["admin"],
            now=NOW,
        )


def test_editing_never_touches_the_status(world):
    """CLAUDE.md and section 4: only the handover service moves a task."""
    task = make_task(board=world["board"], assignees=[world["maria"]], actor=world["admin"])
    db.session.commit()

    task_service.update_task(
        task,
        title="Renamed",
        actor=world["admin"],
        version=task.version,
        now=NOW,
    )
    db.session.commit()

    assert task.status == TaskStatus.TODO.value
    assert task.version == 2


def test_an_unknown_field_is_left_alone(world):
    """PATCH semantics: a field that is not sent keeps its value."""
    task = make_task(board=world["board"], assignees=[world["maria"]], actor=world["admin"])
    task.description = "The original note"
    task.due_date = date(2026, 3, 10)
    db.session.commit()

    task_service.update_task(
        task, title="Renamed", actor=world["admin"], version=task.version, now=NOW
    )
    db.session.commit()

    assert task.description == "The original note"
    assert task.due_date == date(2026, 3, 10)


def test_a_stale_version_refuses(world):
    task = make_task(board=world["board"], assignees=[world["maria"]], actor=world["admin"])
    db.session.commit()

    with pytest.raises(task_service.StaleTask):
        task_service.update_task(task, title="Renamed", actor=world["admin"], version=99, now=NOW)


def test_assignments_are_replaced_wholesale(world):
    task = make_task(board=world["board"], assignees=[world["maria"]], actor=world["admin"])
    db.session.commit()

    task_service.set_assignees(
        task,
        [world["sam"].id],
        actor=world["admin"],
        version=task.version,
        now=NOW,
    )
    db.session.commit()
    db.session.refresh(task)

    assert [row.user_id for row in task.assignees] == [world["sam"].id]


def test_an_admin_cannot_be_assigned(world):
    """Assumption A1, recorded in docs/DECISIONS.md."""
    with pytest.raises(task_service.TaskError):
        task_service.create_task(
            board_id=world["board"].id,
            title="Not for an admin",
            assignee_ids=[world["admin"].id],
            actor=world["admin"],
            now=NOW,
        )


def test_moving_keeps_a_task_in_its_own_column(world):
    """Section 4: dragging reorders. Only a handover changes the column."""
    board = world["board"]
    first = make_task(board=board, title="One", assignees=[world["maria"]], position=1024)
    second = make_task(board=board, title="Two", assignees=[world["maria"]], position=2048)
    third = make_task(board=board, title="Three", assignees=[world["maria"]], position=3072)
    db.session.commit()

    task_service.move_task(third, after_id=first.id, actor=world["admin"], now=NOW)
    db.session.commit()

    order = db.session.scalars(
        db.select(Task).where(Task.board_id == board.id).order_by(Task.position)
    ).all()
    assert [task.title for task in order] == ["One", "Three", "Two"]
    assert all(task.status == TaskStatus.TODO.value for task in order)
    assert second.status == TaskStatus.TODO.value


def test_moving_to_the_front_works(world):
    board = world["board"]
    first = make_task(board=board, title="One", assignees=[world["maria"]], position=1024)
    second = make_task(board=board, title="Two", assignees=[world["maria"]], position=2048)
    db.session.commit()

    task_service.move_task(second, after_id=None, actor=world["admin"], now=NOW)
    db.session.commit()

    assert second.position < first.position


def test_labels_are_attached_and_replaced(world):
    billing = make_label(name="Billing", color="blue")
    urgent = make_label(name="Chase", color="orange")
    db.session.commit()

    task = task_service.create_task(
        board_id=world["board"].id,
        title="Chase the invoice",
        assignee_ids=[world["maria"].id],
        label_ids=[billing.id],
        actor=world["admin"],
        now=NOW,
    )
    db.session.commit()
    assert [row.label_id for row in task.labels] == [billing.id]

    task_service.update_task(
        task,
        label_ids=[urgent.id],
        actor=world["admin"],
        version=task.version,
        now=NOW,
    )
    db.session.commit()
    db.session.refresh(task)
    assert [row.label_id for row in task.labels] == [urgent.id]


def test_archiving_hides_a_task_without_deleting_it(world):
    task = make_task(board=world["board"], assignees=[world["maria"]], actor=world["admin"])
    db.session.commit()

    task_service.archive_task(task, actor=world["admin"], now=NOW)
    db.session.commit()
    assert task.archived_at == NOW

    task_service.restore_task(task, actor=world["admin"], now=NOW)
    db.session.commit()
    assert task.archived_at is None


def test_every_change_leaves_a_trail(world):
    """Section 5: the history is what the handover feed is built from."""
    from app.models import TaskEvent

    task = task_service.create_task(
        board_id=world["board"].id,
        title="Chase the invoice",
        assignee_ids=[world["maria"].id],
        actor=world["admin"],
        now=NOW,
    )
    db.session.commit()

    task_service.update_task(
        task, title="Renamed", actor=world["admin"], version=task.version, now=NOW
    )
    db.session.commit()

    kinds = db.session.scalars(
        db.select(TaskEvent.kind).where(TaskEvent.task_id == task.id).order_by(TaskEvent.id)
    ).all()
    assert kinds == ["created", "edited"]
