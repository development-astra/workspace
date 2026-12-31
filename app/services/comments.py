"""Comments on a task (specification sections 3, 9 and 7.4).

Assumption A2 is the interesting rule: an assignee who is not working may
comment only while nobody else holds the task. Otherwise a comment would be
a way around the lock, which is the one thing section 4 exists to protect.

Section 9 says who hears about a comment - "Current worker and admins,
except the author" - and that the notification is created in the same
transaction as the comment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models import Comment, CommentLike, Task, User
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


@dataclass
class Entry:
    """A comment as it is read: whose thread it is in, and who likes it."""

    row: Comment
    #: The comment at the top of the thread, itself when it answers nothing.
    root_id: int
    #: Who it answers, when that is anybody.
    to: str | None = None
    liked_by: list[str] = field(default_factory=list)
    liked: bool = False
    #: Kept only because somebody answered it. Its words are never sent.
    deleted: bool = False


def conversation(task_id: int, *, viewer: User) -> list[Entry]:
    """Every comment on a task, oldest first, as one level of threads.

    An answer to an answer stays in the same thread and says who it is to,
    so nothing is ever indented twice.
    """
    rows = db.session.scalars(
        select(Comment)
        .options(joinedload(Comment.user))
        .where(Comment.task_id == task_id)
        .order_by(Comment.created_at, Comment.id)
    ).all()
    by_id = {row.id: row for row in rows}

    def root_of(row: Comment) -> int:
        while row.parent_id is not None:
            row = by_id[row.parent_id]
        return row.id

    roots = {row.id: root_of(row) for row in rows}
    answered = {roots[row.id] for row in rows if row.deleted_at is None and row.parent_id}

    likes: dict[int, list[User]] = {}
    for comment_id, person in db.session.execute(
        select(CommentLike.comment_id, User)
        .join(User, User.id == CommentLike.user_id)
        .join(Comment, Comment.id == CommentLike.comment_id)
        .where(Comment.task_id == task_id)
        .order_by(User.name)
    ):
        likes.setdefault(comment_id, []).append(person)

    entries = []
    for row in rows:
        gone = row.deleted_at is not None
        if gone and not (row.parent_id is None and row.id in answered):
            continue
        people = [] if gone else likes.get(row.id, [])
        entries.append(
            Entry(
                row=row,
                root_id=roots[row.id],
                to=by_id[row.parent_id].user.name if row.parent_id else None,
                liked_by=[person.name for person in people],
                liked=any(person.id == viewer.id for person in people),
                deleted=gone,
            )
        )
    return entries


def count_on(task_id: int) -> int:
    return (
        db.session.scalar(
            select(db.func.count())
            .select_from(Comment)
            .where(Comment.task_id == task_id, Comment.deleted_at.is_(None))
        )
        or 0
    )


def add_comment(
    task: Task, body: str, *, actor: User, now: datetime, parent_id: int | None = None
) -> Comment:
    if not can_comment(actor, task):
        raise NotAllowed(_why_not(actor, task))

    answered = None
    if parent_id is not None:
        answered = db.session.get(Comment, parent_id)
        # The same words whichever it is: another task's comment is not news.
        if answered is None or answered.task_id != task.id or answered.deleted_at is not None:
            raise CommentError("The comment you are replying to has been deleted.")

    comment = Comment(task_id=task.id, user_id=actor.id, parent_id=parent_id, body=clean_body(body))
    db.session.add(comment)
    db.session.flush()

    _tell_the_people_who_care(task, comment, actor, answered)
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


def _tell_the_people_who_care(
    task: Task, comment: Comment, author: User, answered: Comment | None
) -> None:
    """Section 9: "Current worker and admins, except the author".

    And the person being answered, while the task is still theirs to see.
    """
    audience = set(notifications.active_admin_ids())
    worker_id = current_worker_id(task.id)
    if worker_id is not None:
        audience.add(worker_id)
    if answered is not None and can_see_task(answered.user, task):
        audience.add(answered.user_id)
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


def set_like(comment: Comment, liked: bool, *, actor: User) -> None:
    """Like a comment, or take that back. Either one twice is the same as once.

    The same people as may comment: somebody who is locked out only reads.
    """
    if not can_comment(actor, comment.task):
        raise NotAllowed(_why_not(actor, comment.task))
    if liked:
        db.session.execute(
            insert(CommentLike)
            .values(comment_id=comment.id, user_id=actor.id)
            .on_conflict_do_nothing()
        )
    else:
        db.session.execute(
            delete(CommentLike).where(
                CommentLike.comment_id == comment.id, CommentLike.user_id == actor.id
            )
        )
    touch(comment.task)
