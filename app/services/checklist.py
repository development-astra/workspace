"""Checklist items on a task (specification sections 3, 5 and 7.4).

Two different permissions meet here, and section 3 keeps them apart:

* **Ticking** an item is work. The admin or whoever is actually working on
  the task may do it, and nobody else.
* **Adding, renaming, reordering and removing** items is editing the task,
  which section 7.5 gives the admin's form.

Neither touches a status, so nothing here goes near the handover service.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select

from app.extensions import db
from app.models import ChecklistItem, Task, User
from app.services.permissions import can_manage_checklist, can_tick_checklist
from app.services.tasks import touch

TEXT_MAX = 300
#: Gaps, so an item can be dropped between two others without renumbering
#: the rest. The same trick as a task's position, on a much smaller list.
POSITION_STEP = Decimal(1024)
#: Section 5 has no limit on how many; this stops one task swallowing a page.
ITEMS_MAX = 100


class ChecklistError(ValueError):
    """A change the specification does not allow."""


class NotAllowed(ChecklistError):
    """The person may see the task but not make this change (section 3)."""


def clean_text(value: str | None) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise ChecklistError("Give the item some words.")
    if len(text) > TEXT_MAX:
        raise ChecklistError(f"A checklist item can be at most {TEXT_MAX} characters.")
    return text


def items_of(task_id: int) -> list[ChecklistItem]:
    return list(
        db.session.scalars(
            select(ChecklistItem)
            .where(ChecklistItem.task_id == task_id)
            .order_by(ChecklistItem.position, ChecklistItem.id)
        )
    )


def progress(task_id: int) -> tuple[int, int]:
    """How many are ticked, out of how many (section 7.3 shows this on a card)."""
    row = db.session.execute(
        select(
            func.count().filter(ChecklistItem.is_done.is_(True)),
            func.count(),
        ).where(ChecklistItem.task_id == task_id)
    ).one()
    return int(row[0]), int(row[1])


def _between(before: ChecklistItem | None, after: ChecklistItem | None) -> Decimal:
    if before is None and after is None:
        return POSITION_STEP
    if before is None:
        return Decimal(after.position) - POSITION_STEP
    if after is None:
        return Decimal(before.position) + POSITION_STEP
    return (Decimal(before.position) + Decimal(after.position)) / 2


def _next_position(task_id: int) -> Decimal:
    last = db.session.scalar(
        select(ChecklistItem)
        .where(ChecklistItem.task_id == task_id)
        .order_by(ChecklistItem.position.desc(), ChecklistItem.id.desc())
        .limit(1)
    )
    return _between(last, None)


def add_item(task: Task, text: str, *, actor: User, now: datetime) -> ChecklistItem:
    if not can_manage_checklist(actor, task):
        raise NotAllowed("Only an admin can change what is on the checklist.")

    if len(items_of(task.id)) >= ITEMS_MAX:
        raise ChecklistError(f"A task can have at most {ITEMS_MAX} checklist items.")

    item = ChecklistItem(
        task_id=task.id,
        text=clean_text(text),
        is_done=False,
        position=_next_position(task.id),
    )
    db.session.add(item)
    db.session.flush()
    touch(task)
    return item


def rename_item(item: ChecklistItem, text: str, *, actor: User, now: datetime) -> ChecklistItem:
    if not can_manage_checklist(actor, item.task):
        raise NotAllowed("Only an admin can change what is on the checklist.")
    item.text = clean_text(text)
    db.session.flush()
    touch(item.task)
    return item


def remove_item(item: ChecklistItem, *, actor: User, now: datetime) -> None:
    if not can_manage_checklist(actor, item.task):
        raise NotAllowed("Only an admin can change what is on the checklist.")
    task = item.task
    db.session.delete(item)
    db.session.flush()
    touch(task)


def set_done(item: ChecklistItem, done: bool, *, actor: User, now: datetime) -> ChecklistItem:
    """Section 3: the admin, or the person actually working on the task."""
    if not can_tick_checklist(actor, item.task):
        raise NotAllowed(
            "You can tick these off while you are working on this task. "
            "Start it first, or ask whoever has it."
        )

    item.is_done = bool(done)
    if item.is_done:
        item.done_by_id = actor.id
        item.done_at = now
    else:
        item.done_by_id = None
        item.done_at = None
    db.session.flush()
    touch(item.task)
    return item


def move_item(
    item: ChecklistItem, *, after_id: int | None, actor: User, now: datetime
) -> ChecklistItem:
    """Reorder within one task's list. Admin only, like the other edits."""
    if not can_manage_checklist(actor, item.task):
        raise NotAllowed("Only an admin can change what is on the checklist.")

    others = [other for other in items_of(item.task_id) if other.id != item.id]

    if after_id is None:
        before, after = None, others[0] if others else None
    else:
        index = next((i for i, other in enumerate(others) if other.id == after_id), None)
        if index is None:
            raise ChecklistError("That item is not on this checklist.")
        before = others[index]
        after = others[index + 1] if index + 1 < len(others) else None

    item.position = _between(before, after)
    db.session.flush()
    touch(item.task)
    return item
