"""JSON routes (specification section 6).

Every listing goes through `visible_tasks(user)`, and every single-task route
through `_task_or_404`, so a member can never learn that a task they are not
assigned to exists (section 3).
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.api import serializers
from app.api.errors import (
    BadRequest,
    Conflict,
    Forbidden,
    NotVisible,
    TaskLocked,
    register_api_errors,
)
from app.extensions import db
from app.models import (
    Board,
    Label,
    Priority,
    Task,
    TaskAssignee,
    TaskLabel,
    TaskStatus,
    User,
    WorkSession,
)
from app.services import boards as board_service
from app.services import handover as handover_service
from app.services import tasks as task_service
from app.services.permissions import is_admin, visible_boards, visible_tasks

bp = Blueprint("api", __name__, url_prefix="/api")
register_api_errors(bp)


def now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


@bp.before_request
def _require_sign_in():
    """Section 6: 401 when logged out, for every route under /api."""
    if not getattr(current_user, "is_authenticated", False):
        from app.api.errors import NotSignedIn

        raise NotSignedIn("Sign in to continue.")
    return None


def _admin_only() -> None:
    """Section 3: 403 for an admin-only action."""
    if not is_admin(current_user):
        raise Forbidden("Only an admin can do that.")


def _body() -> dict:
    data = request.get_json(silent=True)
    if data is None or not isinstance(data, dict):
        raise BadRequest("Send a JSON object.")
    return data


def _ids(data: dict, key: str):
    """Read a list of whole numbers from the body."""
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, list):
        raise BadRequest(f"{key} must be a list of ids.", fields={key: "Expected a list."})
    try:
        return [int(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise BadRequest(
            f"{key} must be a list of ids.", fields={key: "Expected whole numbers."}
        ) from exc


def _task_or_404(task_id: int, *, include_archived: bool = False) -> Task:
    """The one way a single task is fetched.

    Anything the person may not see is 404, never 403: section 3 forbids
    revealing that a task exists.
    """
    task = db.session.scalar(
        visible_tasks(current_user, include_archived=include_archived).where(Task.id == task_id)
    )
    if task is None:
        raise NotVisible()
    return task


def _board_or_404(board_id: int) -> Board:
    board = db.session.scalar(visible_boards(current_user).where(Board.id == board_id))
    if board is None:
        raise NotVisible("That board does not exist.")
    return board


def _decorate(rows: list[Task]) -> list[dict]:
    """Add the people, labels and counts a card shows (section 7.3)."""
    if not rows:
        return []

    ids = [task.id for task in rows]

    assignee_rows = db.session.execute(
        select(TaskAssignee.task_id, User)
        .join(User, User.id == TaskAssignee.user_id)
        .where(TaskAssignee.task_id.in_(ids))
        .order_by(User.name)
    ).all()
    assignees: dict[int, list[User]] = {}
    for task_id, user in assignee_rows:
        assignees.setdefault(task_id, []).append(user)

    label_rows = db.session.execute(
        select(TaskLabel.task_id, Label)
        .join(Label, Label.id == TaskLabel.label_id)
        .where(TaskLabel.task_id.in_(ids))
        .order_by(Label.name)
    ).all()
    labels: dict[int, list[Label]] = {}
    for task_id, label in label_rows:
        labels.setdefault(task_id, []).append(label)

    worker_rows = db.session.execute(
        select(WorkSession.task_id, User)
        .join(User, User.id == WorkSession.user_id)
        .where(WorkSession.task_id.in_(ids), WorkSession.ended_at.is_(None))
    ).all()
    workers = dict(worker_rows)

    return [
        serializers.task(
            task,
            worker=workers.get(task.id),
            labels=labels.get(task.id, []),
            assignees=assignees.get(task.id, []),
        )
        for task in rows
    ]


# --------------------------------------------------------------------------
# Listing
# --------------------------------------------------------------------------


@bp.get("/boards")
@login_required
def list_boards():
    rows = db.session.scalars(visible_boards(current_user).order_by(Board.name)).all()
    return jsonify(
        {"boards": [serializers.board(row, board_service.task_counts(row.id)) for row in rows]}
    )


@bp.get("/boards/<int:board_id>/tasks")
@login_required
def list_tasks(board_id: int):
    """Section 6. Filters: q, label, assignee, priority, due, sort."""
    board = _board_or_404(board_id)

    query = visible_tasks(current_user).where(Task.board_id == board.id)

    search = (request.args.get("q") or "").strip()
    if search:
        pattern = f"%{search}%"
        query = query.where(or_(Task.title.ilike(pattern), Task.description.ilike(pattern)))

    label_id = request.args.get("label", type=int)
    if label_id:
        query = query.where(
            select(TaskLabel.task_id)
            .where(TaskLabel.task_id == Task.id, TaskLabel.label_id == label_id)
            .exists()
        )

    assignee_id = request.args.get("assignee", type=int)
    if assignee_id:
        query = query.where(
            select(TaskAssignee.task_id)
            .where(TaskAssignee.task_id == Task.id, TaskAssignee.user_id == assignee_id)
            .exists()
        )

    priority = request.args.get("priority")
    if priority:
        if priority not in {member.value for member in Priority}:
            raise BadRequest(f"{priority!r} is not a priority.", fields={"priority": "Unknown."})
        query = query.where(Task.priority == priority)

    due = request.args.get("due")
    if due == "overdue":
        query = query.where(Task.due_date < func.current_date())
    elif due == "today":
        query = query.where(Task.due_date == func.current_date())
    elif due == "week":
        query = query.where(
            Task.due_date.is_not(None),
            Task.due_date <= func.current_date() + 7,
        )
    elif due == "none":
        query = query.where(Task.due_date.is_(None))
    elif due:
        raise BadRequest(f"{due!r} is not a due filter.", fields={"due": "Unknown."})

    sort = request.args.get("sort", "position")
    orders = {
        "position": (Task.position, Task.id),
        "due": (Task.due_date.is_(None), Task.due_date, Task.id),
        "title": (func.lower(Task.title), Task.id),
        "newest": (Task.created_at.desc(), Task.id),
    }
    if sort not in orders:
        raise BadRequest(f"{sort!r} is not a sort order.", fields={"sort": "Unknown."})
    query = query.order_by(*orders[sort])

    rows = db.session.scalars(query.options(selectinload(Task.assignees))).all()

    counts = dict.fromkeys((status.value for status in TaskStatus), 0)
    for task in rows:
        counts[task.status] += 1

    return jsonify(
        {
            "board": serializers.board(board),
            # Counts follow what this person can see (section 3).
            "counts": counts,
            "tasks": _decorate(list(rows)),
        }
    )


@bp.get("/tasks/<int:task_id>")
@login_required
def get_task(task_id: int):
    task = _task_or_404(task_id, include_archived=is_admin(current_user))
    return jsonify({"task": _decorate([task])[0]})


# --------------------------------------------------------------------------
# Admin changes
# --------------------------------------------------------------------------


@bp.post("/tasks")
@login_required
def create_task():
    _admin_only()
    data = _body()

    try:
        task = task_service.create_task(
            board_id=int(data.get("board_id") or 0),
            title=data.get("title"),
            description=data.get("description"),
            priority=data.get("priority"),
            due_date=data.get("due_date"),
            assignee_ids=_ids(data, "assignee_ids") or [],
            label_ids=_ids(data, "label_ids") or [],
            actor=current_user,
            now=now(),
        )
    except task_service.TaskError as exc:
        db.session.rollback()
        raise BadRequest(str(exc)) from exc

    db.session.commit()
    return jsonify({"task": _decorate([task])[0]}), 201


@bp.patch("/tasks/<int:task_id>")
@login_required
def edit_task(task_id: int):
    _admin_only()
    task = _task_or_404(task_id, include_archived=True)
    data = _body()

    unset = task_service.UNSET
    try:
        task_service.update_task(
            task,
            actor=current_user,
            version=data.get("version"),
            title=data.get("title", unset),
            description=data.get("description", unset),
            priority=data.get("priority", unset),
            due_date=data.get("due_date", unset),
            label_ids=_ids(data, "label_ids") if "label_ids" in data else unset,
            now=now(),
        )
    except task_service.StaleTask as exc:
        db.session.rollback()
        # Section 6: return the current task so the client can show it.
        raise Conflict(
            str(exc),
            code="stale_version",
            extra={"task": _decorate([_task_or_404(task_id, include_archived=True)])[0]},
        ) from exc
    except task_service.TaskError as exc:
        db.session.rollback()
        raise BadRequest(str(exc)) from exc

    db.session.commit()
    return jsonify({"task": _decorate([task])[0]})


@bp.put("/tasks/<int:task_id>/assignees")
@login_required
def set_assignees(task_id: int):
    _admin_only()
    task = _task_or_404(task_id, include_archived=True)
    data = _body()

    try:
        task_service.set_assignees(
            task,
            _ids(data, "assignee_ids") or [],
            actor=current_user,
            version=data.get("version"),
            now=now(),
        )
    except task_service.StaleTask as exc:
        db.session.rollback()
        # Section 6: return the current task so the client can show it.
        raise Conflict(
            str(exc),
            code="stale_version",
            extra={"task": _decorate([_task_or_404(task_id, include_archived=True)])[0]},
        ) from exc
    except task_service.TaskError as exc:
        db.session.rollback()
        raise BadRequest(str(exc)) from exc

    db.session.commit()
    return jsonify({"task": _decorate([task])[0]})


@bp.post("/tasks/<int:task_id>/archive")
@login_required
def archive_task(task_id: int):
    _admin_only()
    task = _task_or_404(task_id)
    try:
        task_service.archive_task(task, actor=current_user, now=now())
    except task_service.TaskError as exc:
        db.session.rollback()
        raise Conflict(str(exc)) from exc
    db.session.commit()
    return jsonify({"task": _decorate([task])[0]})


@bp.post("/tasks/<int:task_id>/restore")
@login_required
def restore_task(task_id: int):
    _admin_only()
    task = _task_or_404(task_id, include_archived=True)
    try:
        task_service.restore_task(task, actor=current_user, now=now())
    except task_service.TaskError as exc:
        db.session.rollback()
        raise Conflict(str(exc)) from exc
    db.session.commit()
    return jsonify({"task": _decorate([task])[0]})


@bp.post("/tasks/<int:task_id>/move")
@login_required
def move_task(task_id: int):
    """Section 7.3: admins reorder within a column."""
    _admin_only()
    task = _task_or_404(task_id)
    data = _body()

    after = data.get("after_id")
    try:
        task_service.move_task(
            task,
            after_id=int(after) if after is not None else None,
            actor=current_user,
            now=now(),
        )
    except task_service.TaskError as exc:
        db.session.rollback()
        raise BadRequest(str(exc)) from exc
    except (TypeError, ValueError) as exc:
        db.session.rollback()
        raise BadRequest("after_id must be a task id.") from exc

    db.session.commit()
    return jsonify({"task": _decorate([task])[0]})


# --------------------------------------------------------------------------
# Doing the work (specification sections 4 and 6)
#
# Every one of these is a thin wrapper. The rules, the row lock and the
# handover note all live in `app.services.handover`, which is the only code
# allowed to change a task's status or close a work session (section 4.11).
# What belongs here is the translation between HTTP and that service:
# 404 for a task the person cannot see, 400 for a missing note, 409 for a
# rule conflict.
# --------------------------------------------------------------------------


def _work(task_id: int, call, *, include_archived: bool = False):
    """Run one handover action and answer with the task as it now stands."""
    task = _task_or_404(task_id, include_archived=include_archived)
    try:
        call(task)
    except handover_service.NoteRequired as exc:
        db.session.rollback()
        raise BadRequest(str(exc), fields={"done": str(exc), "not_done": str(exc)}) from exc
    except handover_service.Conflict as exc:
        db.session.rollback()
        raise TaskLocked(str(exc)) from exc

    db.session.commit()
    db.session.refresh(task)
    return jsonify({"task": _decorate([task])[0]})


@bp.post("/tasks/<int:task_id>/start")
@login_required
def start_task(task_id: int):
    """Section 4.3. Start or resume; the loser of a race gets 409."""
    return _work(
        task_id,
        lambda task: handover_service.start_task(task.id, current_user.id, now=now()),
    )


@bp.put("/tasks/<int:task_id>/handover-draft")
@login_required
def save_handover_draft(task_id: int):
    """Section 4.4: autosaved a second after typing stops."""
    data = _body()
    return _work(
        task_id,
        lambda task: handover_service.save_draft(
            task.id,
            current_user.id,
            done=data.get("done"),
            not_done=data.get("not_done"),
            now=now(),
        ),
    )


@bp.post("/tasks/<int:task_id>/handover")
@login_required
def hand_over(task_id: int):
    """Section 4.4, or section 4.9 when there is nobody to hand to."""
    data = _body()
    to_member_id = data.get("to_member_id")

    def act(task):
        if to_member_id is None:
            return handover_service.stop_as_sole_assignee(
                task.id,
                current_user.id,
                done=data.get("done"),
                not_done=data.get("not_done"),
                now=now(),
            )
        return handover_service.hand_over(
            task.id,
            current_user.id,
            to_member_id=int(to_member_id),
            done=data.get("done"),
            not_done=data.get("not_done"),
            now=now(),
        )

    return _work(task_id, act)


@bp.post("/tasks/<int:task_id>/complete")
@login_required
def complete_task(task_id: int):
    """Section 4.2: the worker or an admin, and no handover note."""
    return _work(
        task_id,
        lambda task: handover_service.complete_task(task.id, current_user.id, now=now()),
    )


@bp.post("/tasks/<int:task_id>/release")
@login_required
def release_task(task_id: int):
    """Section 4.7. With `to_member_id` this is Reassign, without it Release."""
    _admin_only()
    data = _body()
    to_member_id = data.get("to_member_id")
    return _work(
        task_id,
        lambda task: handover_service.release_task(
            task.id,
            current_user.id,
            to_member_id=int(to_member_id) if to_member_id is not None else None,
            now=now(),
        ),
        include_archived=True,
    )


@bp.post("/tasks/<int:task_id>/open-to-all")
@login_required
def open_to_all(task_id: int):
    """Section 4.2: an admin clears a reservation."""
    _admin_only()
    return _work(
        task_id,
        lambda task: handover_service.open_to_all(task.id, current_user.id, now=now()),
    )


@bp.post("/tasks/<int:task_id>/reopen")
@login_required
def reopen_task(task_id: int):
    """Section 4.2: an admin sends a finished task back to To do."""
    _admin_only()
    return _work(
        task_id,
        lambda task: handover_service.reopen_task(task.id, current_user.id, now=now()),
        include_archived=True,
    )


# --------------------------------------------------------------------------
# Supporting lists
# --------------------------------------------------------------------------


@bp.get("/labels")
@login_required
def list_labels():
    rows = db.session.scalars(select(Label).order_by(Label.name)).all()
    return jsonify({"labels": [serializers.label(row) for row in rows]})


@bp.get("/members")
@login_required
def list_members():
    """Who an admin may assign (assumption A1). Admins only: it is a people list."""
    _admin_only()
    from app.services.permissions import assignable_members

    rows = db.session.scalars(assignable_members()).all()
    return jsonify({"members": [serializers.person(row) for row in rows]})
