"""Turning rows into JSON (specification sections 6 and 7.3).

Only what a card and the task panel need. Contact details on a handover note
are shown to admins and that task's assignees alone (section 4.8), so they are
never serialised here.
"""

from __future__ import annotations

from app.models import Task, User


def person(user: User) -> dict:
    return {"id": user.id, "name": user.name, "is_active": user.is_active}


def label(row) -> dict:
    return {"id": row.id, "name": row.name, "color": row.color}


def board(row, counts: dict | None = None) -> dict:
    body = {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "archived": row.archived_at is not None,
    }
    if counts is not None:
        body["counts"] = counts
    return body


def task(
    row: Task,
    *,
    worker: User | None = None,
    labels: list | None = None,
    assignees: list[User] | None = None,
    checklist: tuple[int, int] | None = None,
    comment_count: int = 0,
    attachment_count: int = 0,
) -> dict:
    """A task as a card and the panel need it (section 7.3)."""
    done, total = checklist or (0, 0)
    return {
        "id": row.id,
        "board_id": row.board_id,
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "priority": row.priority,
        "due_date": row.due_date.isoformat() if row.due_date else None,
        "position": float(row.position),
        "version": row.version,
        "archived": row.archived_at is not None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "reserved_for": person(row.reserved_for) if row.reserved_for else None,
        "worker": person(worker) if worker else None,
        "assignees": [person(user) for user in (assignees or [])],
        "labels": [label(item) for item in (labels or [])],
        "checklist": {"done": done, "total": total},
        "counts": {"comments": comment_count, "attachments": attachment_count},
    }
