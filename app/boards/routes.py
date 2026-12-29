"""Board and task pages (specification sections 6, 7.3, 7.4 and 7.5).

Step 4 builds the data and the permissions. The Board, List and Grid views,
the task panel and dragging are step 7, so the pages here show the four
columns plainly and the task page shows a task's details.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from app.extensions import db
from app.models import (
    Board,
    HandoverNote,
    Label,
    Task,
    TaskLabel,
    TaskStatus,
    User,
    WorkSession,
)
from app.services import boards as board_service
from app.services import handover, schedule
from app.services.permissions import (
    admin_required,
    assignable_members,
    is_admin,
    visible_boards,
    visible_tasks,
)

bp = Blueprint("boards", __name__)

#: Section 4.1 and assumption A3: every board has the same four columns.
COLUMNS = board_service.COLUMNS


def now() -> datetime:
    return datetime.now(UTC)


def _board_or_404(board_id: int) -> Board:
    board = db.session.scalar(visible_boards(current_user).where(Board.id == board_id))
    if board is None:
        abort(404)
    return board


@bp.get("/boards")
@login_required
def index():
    rows = db.session.scalars(visible_boards(current_user).order_by(Board.name)).all()
    return render_template(
        "boards/index.html",
        boards=rows,
        counts={row.id: board_service.task_counts(row.id) for row in rows},
        columns=COLUMNS,
    )


@bp.get("/boards/<int:board_id>")
@login_required
def show(board_id: int):
    board = _board_or_404(board_id)

    tasks = db.session.scalars(
        visible_tasks(current_user)
        .where(Task.board_id == board.id)
        .order_by(Task.position, Task.id)
    ).all()

    workers = dict(
        db.session.execute(
            select(WorkSession.task_id, User)
            .join(User, User.id == WorkSession.user_id)
            .where(
                WorkSession.task_id.in_([task.id for task in tasks] or [0]),
                WorkSession.ended_at.is_(None),
            )
        ).all()
    )

    labels: dict[int, list[Label]] = {}
    for task_id, label in db.session.execute(
        select(TaskLabel.task_id, Label)
        .join(Label, Label.id == TaskLabel.label_id)
        .where(TaskLabel.task_id.in_([task.id for task in tasks] or [0]))
        .order_by(Label.name)
    ).all():
        labels.setdefault(task_id, []).append(label)

    by_column = {status: [] for status, _ in COLUMNS}
    for task in tasks:
        by_column[task.status].append(task)

    return render_template(
        "boards/show.html",
        board=board,
        columns=COLUMNS,
        by_column=by_column,
        workers=workers,
        labels=labels,
        view=request.args.get("view", "board"),
    )


@bp.get("/tasks/<int:task_id>")
@login_required
def task_page(task_id: int):
    """Section 6: a full-page task, for links and phones."""
    task = db.session.scalar(
        visible_tasks(current_user, include_archived=is_admin(current_user)).where(
            Task.id == task_id
        )
    )
    if task is None:
        # Section 3: 404, never 403.
        abort(404)

    # Section 4.6: check for expiry before any read, so nobody is looking at
    # a lock that ran out while the background worker was down.
    if handover.settle_if_due(task.id, now=now()):
        db.session.commit()
        db.session.refresh(task)

    worker = db.session.scalar(
        select(User)
        .join(WorkSession, WorkSession.user_id == User.id)
        .where(WorkSession.task_id == task.id, WorkSession.ended_at.is_(None))
    )
    labels = db.session.scalars(
        select(Label)
        .join(TaskLabel, TaskLabel.label_id == Label.id)
        .where(TaskLabel.task_id == task.id)
        .order_by(Label.name)
    ).all()

    assignees = [assignee.user for assignee in task.assignees if assignee.user.is_active]
    moment = now()

    # Section 4.4: the worker can write the note early, so the dialog opens
    # with whatever they have already said.
    open_session = db.session.scalar(
        select(WorkSession).where(WorkSession.task_id == task.id, WorkSession.ended_at.is_(None))
    )

    return render_template(
        "boards/task.html",
        task=task,
        worker=worker,
        labels=labels,
        assignees=assignees,
        note=latest_note(task),
        system_sentence=handover.system_sentence,
        whatsapp_link=handover.whatsapp_link,
        may_see_contacts=is_admin(current_user)
        or any(person.id == current_user.id for person in assignees),
        draft_done=open_session.draft_done if open_session else None,
        draft_not_done=open_session.draft_not_done if open_session else None,
        hand_to=[
            {
                "id": person.id,
                "name": person.name,
                # Section 4.4: each marked "On shift" or "Off shift".
                "on_shift": schedule.is_on_shift(person, now=moment),
            }
            for person in assignees
            if worker is not None and person.id != worker.id
        ],
    )


def latest_note(task: Task):
    """Section 4.8: the newest note, until the next person starts.

    Once somebody has picked the task up the note belongs to the history
    rather than the top of the page, so it is only shown while the task is
    waiting, paused or back in To do.
    """
    if task.status in (TaskStatus.IN_PROGRESS.value, TaskStatus.DONE.value):
        return None
    return db.session.scalar(
        select(HandoverNote)
        .where(HandoverNote.task_id == task.id)
        .order_by(HandoverNote.id.desc())
        .limit(1)
    )


# --------------------------------------------------------------------------
# Admin: boards
# --------------------------------------------------------------------------


@bp.route("/boards/new", methods=["GET", "POST"])
@admin_required
def new():
    if request.method == "POST":
        try:
            board = board_service.create_board(
                name=request.form.get("name", ""),
                description=request.form.get("description", ""),
                actor=current_user,
            )
            db.session.commit()
        except board_service.BoardError as exc:
            db.session.rollback()
            return render_template("boards/form.html", board=None, error=str(exc)), 400
        return redirect(url_for("boards.show", board_id=board.id))

    return render_template("boards/form.html", board=None, error=None)


@bp.route("/boards/<int:board_id>/edit", methods=["GET", "POST"])
@admin_required
def edit(board_id: int):
    board = db.session.get(Board, board_id)
    if board is None:
        abort(404)

    if request.method == "POST":
        try:
            board_service.update_board(
                board,
                name=request.form.get("name", ""),
                description=request.form.get("description", ""),
            )
            db.session.commit()
        except board_service.BoardError as exc:
            db.session.rollback()
            return render_template("boards/form.html", board=board, error=str(exc)), 400
        flash(f"{board.name} is saved.", "success")
        return redirect(url_for("boards.show", board_id=board.id))

    return render_template("boards/form.html", board=board, error=None)


@bp.post("/boards/<int:board_id>/archive")
@admin_required
def archive(board_id: int):
    board = db.session.get(Board, board_id)
    if board is None:
        abort(404)
    try:
        board_service.archive_board(board, now=now())
        db.session.commit()
    except board_service.BoardError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("boards.show", board_id=board.id))
    flash(f"{board.name} is archived.", "success")
    return redirect(url_for("boards.index"))


# --------------------------------------------------------------------------
# Admin: the new and edit task form (section 7.5)
# --------------------------------------------------------------------------


@bp.get("/tasks/new")
@admin_required
def new_task():
    board_id = request.args.get("board", type=int)
    return render_template(
        "boards/task_form.html",
        task=None,
        boards=db.session.scalars(
            select(Board).where(Board.archived_at.is_(None)).order_by(Board.name)
        ).all(),
        members=db.session.scalars(assignable_members()).all(),
        labels=db.session.scalars(select(Label).order_by(Label.name)).all(),
        board_id=board_id,
    )


@bp.get("/tasks/<int:task_id>/edit")
@admin_required
def edit_task(task_id: int):
    task = db.session.get(Task, task_id)
    if task is None:
        abort(404)
    return render_template(
        "boards/task_form.html",
        task=task,
        boards=db.session.scalars(
            select(Board).where(Board.archived_at.is_(None)).order_by(Board.name)
        ).all(),
        members=db.session.scalars(assignable_members()).all(),
        labels=db.session.scalars(select(Label).order_by(Label.name)).all(),
        board_id=task.board_id,
        chosen_assignees=[assignee.user_id for assignee in task.assignees],
        chosen_labels=list(
            db.session.scalars(select(TaskLabel.label_id).where(TaskLabel.task_id == task.id))
        ),
    )


# --------------------------------------------------------------------------
# Admin: labels (specification sections 6 and 8.3)
# --------------------------------------------------------------------------


@bp.route("/settings/labels", methods=["GET", "POST"], endpoint="labels")
@admin_required
def labels_page():
    error = None

    if request.method == "POST":
        action = request.form.get("action", "create")
        try:
            if action == "create":
                board_service.create_label(
                    name=request.form.get("name", ""),
                    color=request.form.get("color", ""),
                )
            elif action == "update":
                label = db.session.get(Label, request.form.get("label_id", type=int))
                if label is None:
                    abort(404)
                board_service.update_label(
                    label,
                    name=request.form.get("name", ""),
                    color=request.form.get("color", ""),
                )
            elif action == "delete":
                label = db.session.get(Label, request.form.get("label_id", type=int))
                if label is None:
                    abort(404)
                board_service.delete_label(label)
            else:
                abort(400)
            db.session.commit()
        except board_service.BoardError as exc:
            db.session.rollback()
            error = str(exc)
        else:
            return redirect(url_for("boards.labels"))

    return render_template(
        "boards/labels.html",
        labels=db.session.scalars(select(Label).order_by(Label.name)).all(),
        colors=board_service.LABEL_COLORS,
        error=error,
    )
