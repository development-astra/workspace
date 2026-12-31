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


def checklist_item(row) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "text": row.text,
        "done": row.is_done,
        "done_at": row.done_at.isoformat() if row.done_at else None,
        "position": float(row.position),
    }


def comment(entry) -> dict:
    """A comment and who wrote it. The body is text; nothing here is HTML.

    One that was deleted but answered keeps its place and nothing else.
    """
    row = entry.row
    return {
        "id": row.id,
        "task_id": row.task_id,
        "root_id": entry.root_id,
        "parent_id": row.parent_id,
        "to": entry.to,
        "deleted": entry.deleted,
        "body": None if entry.deleted else row.body,
        "author": None if entry.deleted else person(row.user),
        "created_at": row.created_at.isoformat(),
        "edited_at": row.edited_at.isoformat() if row.edited_at else None,
        "liked_by": entry.liked_by,
        "liked": entry.liked,
    }


def attachment(row) -> dict:
    """Never the storage key: it is the only thing protecting the object."""
    return {
        "id": row.id,
        "task_id": row.task_id,
        "filename": row.filename,
        "uploaded_by": row.uploaded_by,
        "content_type": row.content_type,
        "size_bytes": row.size_bytes,
        "uploaded_at": row.created_at.isoformat(),
        "url": f"/attachments/{row.id}",
    }


def notification(row) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "task_id": row.task_id,
        "data": row.data or {},
        "created_at": row.created_at.isoformat(),
        "read": row.read_at is not None,
    }
