"""What each person sees first (specification section 7.2).

Two different questions, which is why there are two functions rather than
one with a flag. A member asks "what am I meant to be doing?"; an admin
asks "is anything stuck?". The answers share almost no rows.

Nothing here decides a rule. Every list is `visible_tasks(user)` narrowed,
and whether a task can actually be started is still the handover service's
business - a dashboard that promised otherwise would be lying by the time
it was read.

Section 7.2 is explicit that version 1 has no charts, so these are lists of
tasks and nothing else.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import and_, exists, or_, select

from app.extensions import db
from app.models import Role, Task, TaskAssignee, TaskStatus, User, WorkSession
from app.services import schedule
from app.services.permissions import visible_tasks

#: "Due soon" is the next week, including today. Long enough to plan a
#: shift around, short enough that the list is still worth reading.
SOON = timedelta(days=7)

#: No screen shows more than this of one kind. A dashboard that scrolls
#: for a minute is not a dashboard.
LIMIT = 20


# --------------------------------------------------------------------------
# A member's day
# --------------------------------------------------------------------------


def working_on(user) -> list[Task]:
    """What this person is holding right now (section 4.3)."""
    return list(
        db.session.scalars(
            visible_tasks(user)
            .join(WorkSession, WorkSession.task_id == Task.id)
            .where(WorkSession.user_id == user.id, WorkSession.ended_at.is_(None))
            .order_by(WorkSession.started_at)
        )
    )


def ready_for(user) -> list[Task]:
    """What this person could pick up now (section 4.2).

    A task counts when nobody holds it and section 4.2 would let this
    person start it: anything in To do, anything paused that is theirs, and
    a waiting task that is either reserved for them or open to all. The
    previous-worker rule of section 4.10 is not applied here, because it
    depends on a shift boundary and the server decides it at the moment the
    start is asked for; a task that would be refused is still one of theirs
    to know about.
    """
    held = select(WorkSession.task_id).where(WorkSession.ended_at.is_(None))
    return list(
        db.session.scalars(
            visible_tasks(user)
            .where(
                Task.id.notin_(held),
                or_(
                    Task.status == TaskStatus.TODO.value,
                    Task.status == TaskStatus.PAUSED.value,
                    and_(
                        Task.status == TaskStatus.WAITING.value,
                        or_(
                            Task.reserved_for_id.is_(None),
                            Task.reserved_for_id == user.id,
                        ),
                    ),
                ),
            )
            .order_by(Task.reserved_for_id.is_(None), Task.due_date.is_(None), Task.due_date)
            .limit(LIMIT)
        )
    )


def due_soon(user, *, today: date) -> list[Task]:
    """Unfinished tasks due in the next week, overdue ones first."""
    return list(
        db.session.scalars(
            visible_tasks(user)
            .where(
                Task.status != TaskStatus.DONE.value,
                Task.due_date.is_not(None),
                Task.due_date <= today + SOON,
            )
            .order_by(Task.due_date, Task.id)
            .limit(LIMIT)
        )
    )


def shift_today(user, *, now: datetime) -> dict:
    """The shift this person is on, or the next one, with its end time.

    A `schedule.Window` is a (start, end) pair, which reads badly in a
    template, so it is unpacked here. `now` says which sentence to use:
    "until 17:00" reads differently from "17:00 to 22:00".
    """
    window = schedule.current_window(user, now=now)
    happening = window is not None
    if window is None:
        window = schedule.next_window(user, now=now)
    if window is None:
        return {"start": None, "end": None, "now": False}
    start, end = window
    return {"start": start, "end": end, "now": happening}


def for_member(user, *, now: datetime, today: date) -> dict:
    return {
        "working_on": working_on(user),
        "ready": ready_for(user),
        "due_soon": due_soon(user, today=today),
        "shift": shift_today(user, now=now),
    }


# --------------------------------------------------------------------------
# An admin's board
# --------------------------------------------------------------------------


def in_flight() -> list[tuple[Task, User, WorkSession]]:
    """Who is working on what right now, longest first."""
    rows = db.session.execute(
        select(Task, User, WorkSession)
        .join(WorkSession, WorkSession.task_id == Task.id)
        .join(User, User.id == WorkSession.user_id)
        .where(WorkSession.ended_at.is_(None), Task.archived_at.is_(None))
        .order_by(WorkSession.started_at)
        .limit(LIMIT)
    ).all()
    return [tuple(row) for row in rows]


def waiting_for_pickup() -> list[Task]:
    """Handovers nobody has taken, longest waiting first."""
    return list(
        db.session.scalars(
            select(Task)
            .where(Task.status == TaskStatus.WAITING.value, Task.archived_at.is_(None))
            .order_by(Task.updated_at, Task.id)
            .limit(LIMIT)
        )
    )


def paused() -> list[Task]:
    """Stopped with nobody else to take them (section 4.1)."""
    return list(
        db.session.scalars(
            select(Task)
            .where(Task.status == TaskStatus.PAUSED.value, Task.archived_at.is_(None))
            .order_by(Task.updated_at, Task.id)
            .limit(LIMIT)
        )
    )


def overdue(*, today: date) -> list[Task]:
    return list(
        db.session.scalars(
            select(Task)
            .where(
                Task.status != TaskStatus.DONE.value,
                Task.archived_at.is_(None),
                Task.due_date.is_not(None),
                Task.due_date < today,
            )
            .order_by(Task.due_date, Task.id)
            .limit(LIMIT)
        )
    )


def on_shift(*, now: datetime) -> list[dict]:
    """Active members who are on shift, with when their shift ends.

    Admins are left out: assumption A1 says they run the board rather than
    take shifts, so a list of who is available means the members.
    """
    people = db.session.scalars(
        select(User)
        .where(User.role == Role.MEMBER.value, User.is_active.is_(True))
        .order_by(User.name)
    ).all()

    here = []
    for person in people:
        window = schedule.current_window(person, now=now)
        if window is not None:
            here.append({"person": person, "start": window[0], "end": window[1]})
    return here


def for_admin(*, now: datetime, today: date) -> dict:
    return {
        "in_flight": in_flight(),
        "waiting": waiting_for_pickup(),
        "paused": paused(),
        "overdue": overdue(today=today),
        "on_shift": on_shift(now=now),
    }


def workers_of(tasks) -> dict[int, User]:
    """Who holds each of these tasks, for the status line on a card."""
    ids = [task.id for task in tasks] or [0]
    return dict(
        db.session.execute(
            select(WorkSession.task_id, User)
            .join(User, User.id == WorkSession.user_id)
            .where(WorkSession.task_id.in_(ids), WorkSession.ended_at.is_(None))
        ).all()
    )


def has_any_task(user) -> bool:
    """Whether this person has anything at all, for the empty state.

    "No tasks assigned to you yet" (section 7.8) is only true when there
    are none; somebody who has finished everything should read something
    else.
    """
    return db.session.scalar(select(exists().where(TaskAssignee.user_id == user.id))) or False
