"""Builders for test data.

Kept out of conftest so tests can import exactly what they use.
"""

from __future__ import annotations

from datetime import time

from app.extensions import db
from app.models import Role, Shift, Theme, User
from app.services.passwords import hash_password

DEFAULT_PASSWORD = "ratchet-finch-dune"


def make_user(
    *,
    name: str = "Test Person",
    email: str = "person@example.test",
    whatsapp: str = "+15550100123",
    role: str = Role.MEMBER.value,
    timezone: str = "UTC",
    password: str | None = DEFAULT_PASSWORD,
    is_active: bool = True,
    theme: str = Theme.AUTO.value,
    shifts: list[tuple[int, str, str]] | None = None,
) -> User:
    user = User(
        name=name,
        email=email.lower(),
        whatsapp=whatsapp,
        role=role,
        timezone=timezone,
        theme=theme,
        is_active=is_active,
        auth_version=1,
        password_hash=hash_password(password) if password else None,
    )
    db.session.add(user)
    db.session.flush()

    for weekday, start, end in shifts or []:
        start_hour, start_minute = (int(part) for part in start.split(":"))
        end_hour, end_minute = (int(part) for part in end.split(":"))
        db.session.add(
            Shift(
                user_id=user.id,
                weekday=weekday,
                start_time=time(start_hour, start_minute),
                end_time=time(end_hour, end_minute),
            )
        )
    db.session.flush()
    return user


def make_admin(**kwargs) -> User:
    kwargs.setdefault("name", "Admin Person")
    kwargs.setdefault("email", "admin@example.test")
    kwargs.setdefault("role", Role.ADMIN.value)
    return make_user(**kwargs)


def make_member(**kwargs) -> User:
    kwargs.setdefault("shifts", [(0, "09:00", "17:00")])
    return make_user(**kwargs)


def make_board(
    *,
    name: str = "Operations",
    description: str | None = None,
    actor: User | None = None,
    **kwargs,
):
    from app.models import Board

    creator = actor or make_admin(
        name="Board Maker", email=f"maker-{name.lower().replace(' ', '-')}@example.test"
    )
    board = Board(name=name, description=description, created_by=creator.id, **kwargs)
    db.session.add(board)
    db.session.flush()
    return board


def make_label(*, name: str = "Billing", color: str = "blue"):
    from app.models import Label

    label = Label(name=name, color=color)
    db.session.add(label)
    db.session.flush()
    return label


def make_task(
    *,
    board,
    title: str = "Chase the invoice",
    assignees: list[User] | None = None,
    actor: User | None = None,
    status: str | None = None,
    labels: list | None = None,
    **kwargs,
):
    """A task straight into the database, so tests do not depend on the API.

    ``status`` is here only to set up a starting point. Nothing but
    ``app.services.handover`` may change a status once a test is running.
    """
    from app.models import Task, TaskAssignee, TaskLabel, TaskStatus

    creator_id = actor or (assignees[0] if assignees else None)
    creator_id = creator_id.id if creator_id is not None else board.created_by
    task = Task(
        board_id=board.id,
        title=title,
        status=status or TaskStatus.TODO.value,
        priority=kwargs.pop("priority", "normal"),
        position=kwargs.pop("position", 1024),
        created_by=creator_id,
        version=1,
        **kwargs,
    )
    db.session.add(task)
    db.session.flush()

    for person in assignees or []:
        db.session.add(
            TaskAssignee(
                task_id=task.id,
                user_id=person.id,
                assigned_by=creator_id,
            )
        )
    for label in labels or []:
        db.session.add(TaskLabel(task_id=task.id, label_id=label.id))
    db.session.flush()
    return task
