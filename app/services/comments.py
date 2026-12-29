"""Comments on a task (specification sections 3, 9 and 7.4).

Assumption A2 is the interesting rule: an assignee who is not working may
comment only while nobody else holds the task. Otherwise a comment would be
a way around the lock, which is the one thing section 4 exists to protect.

Section 9 says who hears about a comment - "Current worker and admins,
except the author" - and that the notification is created in the same
transaction as the comment.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.extensions import db
from app.models import Comment, Task, User
from app.services import notifications
from app.services.notifications import Kind
from app.services.permissions import can_comment, can_see_task, current_worker_id, is_admin
from app.services.tasks import touch

BODY_MAX = 4000


class CommentError(ValueError):
    """A change the specification does not allow."""


class NotAllowed(CommentError):
    """The person may see the task but not say this (section 3)."""


def clean_body(value: str | None) -> str:
    body = (value or "").strip()
    if not body:
        raise CommentError("Write something first.")
    if len(body) > BODY_MAX:
        raise CommentError(f"A comment can be at most {BODY_MAX} characters.")
    return body


def comments_on(task_id: int) -> list[Comment]:
    """Oldest first, which is how a conversation reads."""
    return list(
        db.session.scalars(
            select(Comment)
            .where(Comment.task_id == task_id, Comment.deleted_at.is_(None))
            .order_by(Comment.created_at, Comment.id)
        )
    )


def count_on(task_id: int) -> int:
    return (
        db.session.scalar(
            select(db.func.count())
            .select_from(Comment)
            .where(Comment.task_id == task_id, Comment.deleted_at.is_(None))
        )
        or 0
    )


def add_comment(task: Task, body: str, *, actor: User, now: datetime) -> Comment:
    if not can_comment(actor, task):
        raise NotAllowed(_why_not(actor, task))

    comment = Comment(task_id=task.id, user_id=actor.id, body=clean_body(body))
    db.session.add(comment)
    db.session.flush()

    _tell_the_people_who_care(task, comment, actor)
    touch(task)
    return comment


def _why_not(actor: User, task: Task) -> str:
    """A sentence that says what to do, not which check failed."""
    worker_id = current_worker_id(task.id)
    if worker_id is not None and worker_id != actor.id:
        worker = db.session.get(User, worker_id)
        name = worker.name if worker else "Somebody"
        return f"{name} is working on this task. You can comment once it is handed over."
    return "You can only comment on your own tasks."


def _tell_the_people_who_care(task: Task, comment: Comment, author: User) -> None:
    """Section 9: "Current worker and admins, except the author"."""
    audience = set(notifications.active_admin_ids())
    worker_id = current_worker_id(task.id)
    if worker_id is not None:
        audience.add(worker_id)
    audience.discard(author.id)

    notifications.notify_all(
        audience,
        kind=Kind.COMMENTED,
        task_id=task.id,
        data={"task_title": task.title, "by": author.name, "comment_id": comment.id},
        # A retry of the same transaction must not say it twice (section 9).
        dedupe_key=f"comment:{comment.id}",
    )


def edit_comment(comment: Comment, body: str, *, actor: User, now: datetime) -> Comment:
    """Only the author, and only while they could write one at all.

    Nobody edits somebody else's words, admins included: a handover is a
    record of what was said, and an edited record is worth less than none.
    """
    if comment.deleted_at is not None:
        raise CommentError("That comment has been deleted.")
    if comment.user_id != actor.id:
        raise NotAllowed("You can only edit your own comments.")
    if not can_comment(actor, comment.task):
        raise NotAllowed(_why_not(actor, comment.task))

    comment.body = clean_body(body)
    comment.edited_at = now
    db.session.flush()
    touch(comment.task)
    return comment


def delete_comment(comment: Comment, *, actor: User, now: datetime) -> Comment:
    """The author, or an admin. Marked deleted rather than removed, so the
    history of a task stays a history."""
    if not can_see_task(actor, comment.task):
        raise NotAllowed("You can only delete your own comments.")
    if comment.user_id != actor.id and not is_admin(actor):
        raise NotAllowed("You can only delete your own comments.")
    if comment.deleted_at is None:
        comment.deleted_at = now
        db.session.flush()
        touch(comment.task)
    return comment
