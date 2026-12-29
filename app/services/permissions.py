"""Every permission check, in one place (specification section 3).

    Enforce every rule on the server. Hiding a button is not enough.
    Unassigned members get 404, not 403, so a task's existence is not
    revealed. This covers tasks, comments, files, search results, counts and
    notifications.
    Keep the checks in one module, app/services/permissions.py, and use one
    query helper, visible_tasks(user), everywhere tasks are listed.

Nothing outside this module decides who may see or change a task.
"""

from __future__ import annotations

from functools import wraps

from flask import abort
from flask_login import current_user
from sqlalchemy import Select, exists, select

from app.extensions import db
from app.models import Board, Role, Task, TaskAssignee, User, WorkSession

# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------


def is_admin(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and getattr(user, "is_admin", False))


def is_member(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and not getattr(user, "is_admin", False))


def admin_required(view):
    """403 for a signed-in member, the login page for a visitor.

    Section 3: an admin-only action is 403, not 404. The 404 rule is about not
    revealing that a *task* exists; the admin screens are no secret.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not getattr(current_user, "is_authenticated", False):
            from flask import redirect, request, url_for

            return redirect(url_for("auth.login", next=request.full_path))
        if not is_admin(current_user):
            abort(403)
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------
# What a person may see
# --------------------------------------------------------------------------


def visible_tasks(user, *, include_archived: bool = False) -> Select:
    """The one query helper every listing of tasks must go through.

    Admins see every task. A member sees only the tasks they are assigned to;
    everything else must behave as though it does not exist (section 3).
    """
    query = select(Task)

    if not include_archived:
        query = query.where(Task.archived_at.is_(None))

    if is_admin(user):
        return query

    if not getattr(user, "is_authenticated", False):
        # A visitor sees nothing at all.
        return query.where(False)

    return query.where(
        exists().where(
            TaskAssignee.task_id == Task.id,
            TaskAssignee.user_id == user.id,
        )
    )


def can_see_task(user, task: Task) -> bool:
    if task is None:
        return False
    if task.archived_at is not None and not is_admin(user):
        return False
    if is_admin(user):
        return True
    if not getattr(user, "is_authenticated", False):
        return False
    return any(assignee.user_id == user.id for assignee in task.assignees)


def is_assignee(user, task: Task) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    return any(assignee.user_id == user.id for assignee in task.assignees)


def visible_boards(user) -> Select:
    """Section 3: a member sees a board only if it has a task assigned to them."""
    query = select(Board).where(Board.archived_at.is_(None))

    if is_admin(user):
        return query

    if not getattr(user, "is_authenticated", False):
        return query.where(False)

    return query.where(
        exists().where(
            Task.board_id == Board.id,
            Task.archived_at.is_(None),
            exists()
            .where(
                TaskAssignee.task_id == Task.id,
                TaskAssignee.user_id == user.id,
            )
            .correlate(Task),
        )
    )


def can_see_board(user, board: Board) -> bool:
    if board is None:
        return False
    if is_admin(user):
        return board.archived_at is None or True
    found = db.session.scalar(visible_boards(user).where(Board.id == board.id).limit(1))
    return found is not None


# --------------------------------------------------------------------------
# What a person may add to a task (section 3)
# --------------------------------------------------------------------------


def current_worker_id(task_id: int) -> int | None:
    """Who holds this task right now, or None.

    Three of section 3's rows turn on this one fact, so it is asked once
    here rather than in each of them.
    """
    return db.session.scalar(
        select(WorkSession.user_id).where(
            WorkSession.task_id == task_id, WorkSession.ended_at.is_(None)
        )
    )


def can_tick_checklist(user, task: Task) -> bool:
    """Section 3: the admin, or the assignee who is working on it."""
    if not can_see_task(user, task):
        return False
    if is_admin(user):
        return True
    return is_assignee(user, task) and current_worker_id(task.id) == user.id


def can_upload(user, task: Task) -> bool:
    """Section 3 gives files the same row as ticking a checklist item."""
    return can_tick_checklist(user, task)


def can_comment(user, task: Task) -> bool:
    """Section 3 and assumption A2.

    An assignee who is not working may still comment, but only while nobody
    else holds the task: otherwise a comment would be a way around the lock.
    """
    if not can_see_task(user, task):
        return False
    if is_admin(user):
        return True
    if not is_assignee(user, task):
        return False
    worker = current_worker_id(task.id)
    return worker is None or worker == user.id


def can_manage_checklist(user, task: Task) -> bool:
    """Adding, renaming and removing items, which section 7.5 gives the
    admin's task form. Ticking is a different question."""
    return is_admin(user) and can_see_task(user, task)


# --------------------------------------------------------------------------
# Assignees
# --------------------------------------------------------------------------


def assignable_members() -> Select:
    """Who an admin may assign: active members.

    Assumption A1: admins manage tasks and are not assigned to them.
    """
    return (
        select(User)
        .where(User.role == Role.MEMBER.value, User.is_active.is_(True))
        .order_by(User.name)
    )


def may_be_assigned(user: User) -> bool:
    return user.role == Role.MEMBER.value and user.is_active
