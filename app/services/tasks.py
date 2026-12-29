"""Creating and editing tasks (specification sections 3, 4.7, 5, 6 and 7.5).

Nothing here changes `tasks.status` or touches a work session: section 4.11
reserves that for `app/services/handover.py`, built in step 5. These are the
admin's edits — title, description, labels, priority, due date, assignees,
order and archiving.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select, update

from app.extensions import db
from app.models import (
    Label,
    Priority,
    Task,
    TaskAssignee,
    TaskEvent,
    TaskLabel,
    TaskStatus,
    User,
)
from app.services.permissions import may_be_assigned


class _Unset:
    """Distinguishes "not sent" from "sent as empty" in a PATCH."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET = _Unset()

TITLE_MAX = 200
DESCRIPTION_MAX = 10_000

#: Gap left between positions, so a card can be dropped between two others
#: without renumbering the column.
POSITION_STEP = Decimal("1024")


class TaskError(ValueError):
    """A change the specification does not allow."""


class StaleTask(TaskError):
    """Section 6: the submitted version is not the current one."""


def record_event(task: Task, kind: str, actor: User | None, **data) -> TaskEvent:
    """Append to the task's history. Section 5: append only, never edited."""
    event = TaskEvent(
        task_id=task.id,
        actor_id=actor.id if actor is not None else None,
        kind=kind,
        data=data or {},
    )
    db.session.add(event)
    return event


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def clean_title(value: str | None) -> str:
    title = (value or "").strip()
    if not title:
        raise TaskError("Give the task a title.")
    if len(title) > TITLE_MAX:
        raise TaskError(f"A title can be at most {TITLE_MAX} characters.")
    return title


def clean_description(value: str | None) -> str | None:
    if value is None:
        return None
    description = value.strip()
    if not description:
        return None
    if len(description) > DESCRIPTION_MAX:
        raise TaskError(f"A description can be at most {DESCRIPTION_MAX} characters.")
    return description


def clean_priority(value: str | None) -> str:
    if value is None:
        return Priority.NORMAL.value
    if value not in {member.value for member in Priority}:
        raise TaskError(f"{value!r} is not a priority.")
    return value


def clean_due_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TaskError("Use a date like 2027-01-31.") from exc


def resolve_assignees(user_ids: list[int], *, require_one: bool = True) -> list[User]:
    """Section 7.5: assignees are required, and more than one is allowed.

    `require_one` is relaxed only for a finished task, which section 4.7
    allows to have nobody left on it.
    """
    unique = list(dict.fromkeys(user_ids or []))
    if not unique:
        if require_one:
            raise TaskError("Assign the task to at least one person.")
        return []

    people = db.session.scalars(select(User).where(User.id.in_(unique))).all()
    found = {person.id: person for person in people}

    missing = [key for key in unique if key not in found]
    if missing:
        raise TaskError("One of the people chosen no longer exists.")

    for person in people:
        if not may_be_assigned(person):
            # Assumption A1: admins are not assigned tasks.
            raise TaskError(f"{person.name} cannot be assigned tasks. Choose an active member.")

    return [found[key] for key in unique]


def resolve_labels(label_ids: list[int]) -> list[Label]:
    unique = list(dict.fromkeys(label_ids or []))
    if not unique:
        return []
    labels = db.session.scalars(select(Label).where(Label.id.in_(unique))).all()
    if len(labels) != len(unique):
        raise TaskError("One of the labels chosen no longer exists.")
    return list(labels)


# --------------------------------------------------------------------------
# Positions
# --------------------------------------------------------------------------


def next_position(board_id: int, status: str) -> Decimal:
    highest = db.session.scalar(
        select(func.max(Task.position)).where(Task.board_id == board_id, Task.status == status)
    )
    return (Decimal(highest) if highest is not None else Decimal(0)) + POSITION_STEP


def position_between(
    before: Task | None, after: Task | None, board_id: int, status: str
) -> Decimal:
    """Where to put a card dropped between two others."""
    if before is None and after is None:
        return next_position(board_id, status)
    if before is None:
        return Decimal(after.position) - POSITION_STEP
    if after is None:
        return Decimal(before.position) + POSITION_STEP
    return (Decimal(before.position) + Decimal(after.position)) / 2


def touch(task: Task) -> None:
    """Say that something about this task changed.

    A comment, a ticked checklist item or a new file does not alter the
    task row, but a card on the board shows all three. One timestamp on the
    task is what `/api/updates` reads, so everything a card shows writes it
    (section 9).

    The time comes from the database, not from a `now` handed in, because
    it has to be comparable with the cursor `/api/updates` gives out, and
    that is read from the same clock.
    """
    db.session.execute(
        update(Task).where(Task.id == task.id).values(updated_at=func.clock_timestamp())
    )
    db.session.expire(task, ["updated_at"])


# --------------------------------------------------------------------------
# Creating and editing
# --------------------------------------------------------------------------


def create_task(
    *,
    board_id: int,
    title: str,
    assignee_ids: list[int],
    actor: User,
    description: str | None = None,
    priority: str | None = None,
    due_date=None,
    label_ids: list[int] | None = None,
    checklist: list[str] | None = None,
    now: datetime,
) -> Task:
    """Admins create tasks (section 3). A new task starts in To do."""
    from app.models import Board

    board = db.session.get(Board, board_id)
    if board is None or board.archived_at is not None:
        raise TaskError("That board does not exist.")

    people = resolve_assignees(assignee_ids)
    labels = resolve_labels(label_ids or [])

    task = Task(
        board_id=board_id,
        title=clean_title(title),
        description=clean_description(description),
        priority=clean_priority(priority),
        due_date=clean_due_date(due_date),
        status=TaskStatus.TODO.value,
        position=next_position(board_id, TaskStatus.TODO.value),
        created_by=actor.id,
        version=1,
    )
    db.session.add(task)
    db.session.flush()

    for person in people:
        db.session.add(TaskAssignee(task_id=task.id, user_id=person.id, assigned_by=actor.id))
    for label in labels:
        db.session.add(TaskLabel(task_id=task.id, label_id=label.id))

    db.session.flush()

    record_event(
        task,
        "created",
        actor,
        title=task.title,
        assignees=[person.id for person in people],
    )

    # Section 7.5: the form offers a checklist, so a task can arrive with
    # one. Imported here rather than at the top, because the checklist
    # service needs `touch` from this module.
    if checklist:
        from app.services import checklist as checklist_service

        for text in checklist:
            checklist_service.add_item(task, text, actor=actor, now=now)

    # Section 9, first row: the new assignee is told.
    _tell_new_assignees(task, [person.id for person in people], actor)
    return task


def _tell_new_assignees(task: Task, user_ids: list[int], actor: User) -> None:
    """Section 9: whoever has just been put on a task hears about it.

    The admin who made the change is left out: they already know, and a
    notification about your own action is noise.

    Deduplicated per task and person, so an admin who saves the same
    assignee list twice does not send it twice.
    """
    from app.services import notifications

    notifications.notify_all(
        [user_id for user_id in user_ids if user_id != actor.id],
        kind=notifications.Kind.ASSIGNED,
        task_id=task.id,
        data={"title": task.title, "by": actor.name},
        dedupe_key=f"assigned:{task.id}",
    )


def check_version(task: Task, version) -> None:
    """Section 6: a stale version returns 409 and never overwrites silently."""
    if version is None:
        raise StaleTask("Send the task's version with the change.")
    try:
        submitted = int(version)
    except (TypeError, ValueError) as exc:
        raise StaleTask("Send the task's version with the change.") from exc
    if submitted != task.version:
        raise StaleTask(
            "Someone else changed this task while you were editing it. "
            "Check the current version before saving again."
        )


def update_task(
    task: Task,
    *,
    actor: User,
    version,
    title=UNSET,
    description=UNSET,
    priority=UNSET,
    due_date=UNSET,
    label_ids=UNSET,
    now: datetime,
) -> Task:
    """Edit a task's details. Never its status: sections 4.2 and 4.11.

    A field left out is unchanged; a field sent as null is cleared. Section 6
    says there is no status field in the edit form or API, and there is none
    here.
    """
    check_version(task, version)

    changed: dict[str, object] = {}

    if title is not UNSET:
        cleaned = clean_title(title)
        if cleaned != task.title:
            changed["title"] = cleaned
            task.title = cleaned

    if description is not UNSET:
        cleaned = clean_description(description)
        if cleaned != task.description:
            # The text itself is not written to the history: section 12 keeps
            # handover text and the like out of the record.
            changed["description"] = True
            task.description = cleaned

    if priority is not UNSET:
        cleaned = clean_priority(priority)
        if cleaned != task.priority:
            changed["priority"] = cleaned
            task.priority = cleaned

    if due_date is not UNSET:
        cleaned = clean_due_date(due_date)
        if cleaned != task.due_date:
            changed["due_date"] = cleaned.isoformat() if cleaned else None
            task.due_date = cleaned

    if label_ids is not UNSET:
        labels = resolve_labels(label_ids)
        wanted = {label.id for label in labels}
        current = set(
            db.session.scalars(select(TaskLabel.label_id).where(TaskLabel.task_id == task.id))
        )
        if wanted != current:
            db.session.query(TaskLabel).filter(TaskLabel.task_id == task.id).delete()
            for label in labels:
                db.session.add(TaskLabel(task_id=task.id, label_id=label.id))
            changed["labels"] = sorted(wanted)

    if changed:
        task.version += 1
        record_event(task, "edited", actor, **changed)

    db.session.flush()
    return task


def set_assignees(task: Task, user_ids: list[int], *, actor: User, version, now: datetime) -> Task:
    """Admins replace the assignee list (section 6).

    Section 4.7: a task always has at least one active assignee, and the last
    one cannot be removed from a task that is not done.

    Changing who is assigned can also change where the task belongs - the
    current worker may have just been removed, or a paused task may now have
    somebody else who could take it. Those are section 4 rules, so the
    handover service decides them; this function only owns the rows.
    """
    check_version(task, version)

    # Section 4.7: a finished task may end up with nobody on it; anything
    # unfinished must keep at least one person who can work on it.
    unfinished = task.status != TaskStatus.DONE.value
    people = resolve_assignees(user_ids, require_one=unfinished)

    before = {assignee.user_id for assignee in task.assignees}
    after = {person.id for person in people}

    if before == after:
        return task

    db.session.query(TaskAssignee).filter(TaskAssignee.task_id == task.id).delete()
    db.session.flush()
    for person in people:
        db.session.add(TaskAssignee(task_id=task.id, user_id=person.id, assigned_by=actor.id))

    task.version += 1
    db.session.flush()

    record_event(
        task,
        "assignees_changed",
        actor,
        added=sorted(after - before),
        removed=sorted(before - after),
    )

    # Section 9, first row. Told before the handover service runs, so that
    # somebody added to a task hears about the task itself before they hear
    # that it has been released or reserved for them.
    _tell_new_assignees(task, sorted(after - before), actor)

    # Imported here: the handover service imports this module for
    # `record_event`, and only one of the two can be the one that waits.
    from app.services import handover

    handover.after_assignees_changed(task.id, actor_id=actor.id, removed=before - after, now=now)
    return task


def archive_task(task: Task, *, actor: User, now: datetime) -> Task:
    if task.archived_at is not None:
        raise TaskError("That task is already archived.")
    task.archived_at = now
    task.version += 1
    record_event(task, "archived", actor)
    db.session.flush()
    return task


def restore_task(task: Task, *, actor: User, now: datetime) -> Task:
    if task.archived_at is None:
        raise TaskError("That task is not archived.")
    task.archived_at = None
    task.version += 1
    record_event(task, "restored", actor)
    db.session.flush()
    return task


def move_task(task: Task, *, after_id: int | None, actor: User, now: datetime) -> Task:
    """Admins reorder within a column (section 7.3).

    Moving between columns is a status change, which only the handover service
    may make (section 4.11). This changes order alone.
    """
    column = db.session.scalars(
        select(Task)
        .where(
            Task.board_id == task.board_id,
            Task.status == task.status,
            Task.archived_at.is_(None),
            Task.id != task.id,
        )
        .order_by(Task.position, Task.id)
    ).all()

    if after_id is None:
        before, after = None, column[0] if column else None
    else:
        index = next((i for i, other in enumerate(column) if other.id == after_id), None)
        if index is None:
            raise TaskError("That task is not in this column.")
        before = column[index]
        after = column[index + 1] if index + 1 < len(column) else None

    task.position = position_between(before, after, task.board_id, task.status)
    db.session.flush()
    record_event(task, "moved", actor, after=after_id)
    return task
