"""Notifications (specification section 9).

    Create notifications in the same transaction as the event.
    Give repeatable events a `dedupe_key` so a retry cannot create a
    duplicate.

The second rule is the reason this module exists rather than a few inline
`db.session.add` calls. Two background workers may overlap during a
deployment (section 10), and a retried transaction must not notify anybody
twice. The deduplication is done by PostgreSQL, with `ON CONFLICT DO
NOTHING` against the unique index on `dedupe_key`, so it holds across
connections rather than only inside one process.

Nothing here decides *who* should be told; that is the handover service's
business, because it is a rule. This module knows how to tell them.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.extensions import db
from app.models import Notification, Role, TaskAssignee, User


class Kind:
    """The events of section 9, named once."""

    ASSIGNED = "task_assigned"
    STARTED = "task_started"
    HANDED_OVER = "handed_over"
    AUTO_HANDOVER = "auto_handover"
    PAUSED = "task_paused"
    RELEASED = "released"
    REASSIGNED = "reassigned"
    SHIFT_REMINDER = "shift_reminder"
    COMMENTED = "comment_added"
    COMPLETED = "task_completed"


def notify(
    *,
    user_id: int,
    kind: str,
    task_id: int | None = None,
    data: dict | None = None,
    dedupe_key: str | None = None,
) -> bool:
    """Tell one person about one thing. True when a row was created.

    A `dedupe_key` that is already present is not an error: it means
    somebody, or some other worker, got there first.
    """
    statement = insert(Notification).values(
        user_id=user_id,
        task_id=task_id,
        kind=kind,
        data=data or {},
        dedupe_key=dedupe_key,
    )
    if dedupe_key is not None:
        statement = statement.on_conflict_do_nothing(index_elements=["dedupe_key"])
    result = db.session.execute(statement)
    return result.rowcount > 0


def notify_all(
    user_ids: Iterable[int],
    *,
    kind: str,
    task_id: int | None = None,
    data: dict | None = None,
    dedupe_key: str | None = None,
) -> int:
    """Tell several people the same thing. Returns how many were told.

    Each person gets their own deduplication key, built from the shared one,
    so one person already having been told does not silence the rest.
    """
    told = 0
    for user_id in sorted(set(user_ids)):
        key = f"{dedupe_key}:{user_id}" if dedupe_key else None
        if notify(user_id=user_id, kind=kind, task_id=task_id, data=data, dedupe_key=key):
            told += 1
    return told


def active_admin_ids() -> list[int]:
    """Everyone who should hear when a task needs attention (section 9)."""
    return list(
        db.session.scalars(
            select(User.id).where(User.role == Role.ADMIN.value, User.is_active.is_(True))
        )
    )


def active_assignee_ids(task_id: int, *, excluding: Iterable[int] = ()) -> list[int]:
    """The people who could pick this task up, minus anyone named."""
    left_out = set(excluding)
    return [
        user_id
        for user_id in db.session.scalars(
            select(TaskAssignee.user_id)
            .join(User, User.id == TaskAssignee.user_id)
            .where(TaskAssignee.task_id == task_id, User.is_active.is_(True))
            .order_by(TaskAssignee.user_id)
        )
        if user_id not in left_out
    ]


def unread_count(user_id: int) -> int:
    return (
        db.session.scalar(
            select(db.func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        )
        or 0
    )


def recent(user_id: int, *, unread_only: bool = False, limit: int = 100) -> list[Notification]:
    """One person's notifications, newest first."""
    query = (
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    return list(db.session.scalars(query))


def day_label(day: date, today: date) -> str:
    """The heading over one day's notifications, as a person would say it."""
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    label = f"{day:%A} {day.day} {day:%B}"
    return label if day.year == today.year else f"{label} {day.year}"


def mark_read(user_id: int, *, now: datetime, ids: Iterable[int] | None = None) -> int:
    """Mark notifications read. Without `ids`, marks every unread one."""
    query = db.session.query(Notification).filter(
        Notification.user_id == user_id, Notification.read_at.is_(None)
    )
    if ids is not None:
        wanted = list(ids)
        if not wanted:
            return 0
        query = query.filter(Notification.id.in_(wanted))
    return query.update({Notification.read_at: now}, synchronize_session=False)


# --------------------------------------------------------------------------
# Saying it in words (section 7.1's notifications screen)
# --------------------------------------------------------------------------

#: One sentence per row of section 9's table. Written as the person reading
#: it would hear it, in the past tense, with the task's own title alongside
#: rather than inside, so a long title cannot swallow the sentence.
SENTENCES = {
    Kind.ASSIGNED: "{by} put you on this task.",
    Kind.STARTED: "{worker} started working on this task.",
    Kind.HANDED_OVER: "{from_} handed this task to you.",
    Kind.AUTO_HANDOVER: "{from_}'s shift ended, so this task is waiting for someone.",
    Kind.PAUSED: "{worker} stopped work and this task is paused.",
    Kind.RELEASED: "This task was released and is free to pick up.",
    Kind.REASSIGNED: "This task is now reserved for {to}.",
    Kind.SHIFT_REMINDER: "Your shift ends in 15 minutes. Hand this task over or finish it.",
    Kind.COMMENTED: "{by} commented on this task.",
    Kind.COMPLETED: "{by} completed this task.",
}

FALLBACK = "Something changed on this task."

#: One icon and one tone per kind, so a hundred rows can be read by shape
#: and colour before they are read as sentences. The tones are the board's
#: own: green for finished, blue for under way, gold for anything waiting
#: on a person. Presentation, but kept beside the sentences because they
#: are the same list and must not fall out of step with it.
ICONS = {
    Kind.ASSIGNED: ("users", "neutral"),
    Kind.STARTED: ("play", "working"),
    Kind.HANDED_OVER: ("arrow-left-right", "waiting"),
    Kind.AUTO_HANDOVER: ("arrow-left-right", "waiting"),
    Kind.PAUSED: ("clock", "waiting"),
    Kind.RELEASED: ("users", "waiting"),
    Kind.REASSIGNED: ("users", "neutral"),
    Kind.SHIFT_REMINDER: ("clock", "waiting"),
    Kind.COMMENTED: ("message-square", "neutral"),
    Kind.COMPLETED: ("square-check-big", "done"),
}

FALLBACK_ICON = ("bell", "neutral")


def icon_of(row: Notification) -> str:
    """The icon name for one notification."""
    return ICONS.get(row.kind, FALLBACK_ICON)[0]


def tone_of(row: Notification) -> str:
    """The colour tone for one notification: done, working, waiting, neutral."""
    return ICONS.get(row.kind, FALLBACK_ICON)[1]


def sentence(row: Notification) -> str:
    """What one notification says.

    The data was written when the event happened, so names here are the
    names as they were then. A missing name means the row came from an
    older version of the data, not that it should be dropped: the sentence
    falls back to a plain one rather than showing a gap.
    """
    data = dict(row.data or {})
    # `from` and `to` are the words the events use; `from` is a keyword.
    data["from_"] = data.get("from", "")
    try:
        text = SENTENCES.get(row.kind, FALLBACK).format(**data)
    except (KeyError, IndexError):
        return FALLBACK
    return text if text.strip() else FALLBACK


def title_of(row: Notification) -> str:
    """The task's title as it was when the event happened."""
    data = row.data or {}
    return data.get("title") or data.get("task_title") or ""
