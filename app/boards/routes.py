"""Board and task pages (specification sections 6, 7.3, 7.4 and 7.5).

A board is shown as Board, List or Grid, and each person's last choice is
remembered. A task opens as a panel over the board, or as a full page when
its link is followed on its own: both render the same partial, so there is
one place where a task's details are written down.

Dragging a card is a shortcut for an action, never a fourth way of changing
a status: the card's new column decides which of section 4.2's actions the
browser asks the API for, and the API decides whether it is allowed.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models import (
    Attachment,
    Board,
    ChecklistItem,
    Comment,
    HandoverNote,
    Label,
    Task,
    TaskAssignee,
    TaskEvent,
    TaskLabel,
    TaskStatus,
    User,
    WorkSession,
)
from app.services import attachments as attachment_service
from app.services import boards as board_service
from app.services import checklist as checklist_service
from app.services import comments as comment_service
from app.services import handover, schedule
from app.services import search as search_service
from app.services.clock import today_for
from app.services.permissions import (
    admin_required,
    assignable_members,
    can_comment,
    can_manage_checklist,
    can_tick_checklist,
    can_upload,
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


def _workers(task_ids: list[int]) -> dict[int, User]:
    """Who holds each task right now (section 4.3)."""
    return dict(
        db.session.execute(
            select(WorkSession.task_id, User)
            .join(User, User.id == WorkSession.user_id)
            .where(WorkSession.task_id.in_(task_ids or [0]), WorkSession.ended_at.is_(None))
        ).all()
    )


def _labels(task_ids: list[int]) -> dict[int, list[Label]]:
    found: dict[int, list[Label]] = {}
    for task_id, label in db.session.execute(
        select(TaskLabel.task_id, Label)
        .join(Label, Label.id == TaskLabel.label_id)
        .where(TaskLabel.task_id.in_(task_ids or [0]))
        .order_by(Label.name)
    ).all():
        found.setdefault(task_id, []).append(label)
    return found


def _counts(task_ids: list[int]) -> dict[int, dict[str, int]]:
    """Checklist progress, file and comment counts for a card (section 7.3).

    The checklist, files and comments themselves are step 8; the numbers
    come from the tables that already hold them, so a card is complete the
    moment that step fills them in.
    """
    ids = task_ids or [0]
    blank = {"checklist_done": 0, "checklist_total": 0, "files": 0, "comments": 0}
    totals: dict[int, dict[str, int]] = {task_id: dict(blank) for task_id in task_ids}

    rows = db.session.execute(
        select(
            ChecklistItem.task_id,
            func.count(),
            func.count().filter(ChecklistItem.is_done.is_(True)),
        )
        .where(ChecklistItem.task_id.in_(ids))
        .group_by(ChecklistItem.task_id)
    ).all()
    for task_id, total, done in rows:
        totals[task_id]["checklist_total"] = total
        totals[task_id]["checklist_done"] = done

    for task_id, count in db.session.execute(
        select(Attachment.task_id, func.count())
        .where(Attachment.task_id.in_(ids), Attachment.deleted_at.is_(None))
        .group_by(Attachment.task_id)
    ).all():
        totals[task_id]["files"] = count

    for task_id, count in db.session.execute(
        select(Comment.task_id, func.count())
        .where(Comment.task_id.in_(ids), Comment.deleted_at.is_(None))
        .group_by(Comment.task_id)
    ).all():
        totals[task_id]["comments"] = count

    return totals


@bp.get("/boards")
@login_required
def index():
    rows = db.session.scalars(visible_boards(current_user).order_by(Board.name)).all()
    by_board: dict[int, list[Task]] = {row.id: [] for row in rows}
    query = visible_tasks(current_user).where(Task.board_id.in_(by_board))
    for task in db.session.scalars(
        query.options(selectinload(Task.assignees).selectinload(TaskAssignee.user))
    ):
        by_board[task.board_id].append(task)
    today = today_for(current_user)
    return render_template(
        "boards/index.html",
        boards=rows,
        summaries={row.id: board_service.summarise(by_board[row.id], today=today) for row in rows},
        columns=COLUMNS,
    )


@bp.get("/boards/<int:board_id>")
@login_required
def show(board_id: int):
    board = _board_or_404(board_id)

    # Section 7.1's sort control. Board order is the default, because that
    # is the one an admin set by hand and the only one a drag can change.
    sort = search_service.clean_sort(request.args.get("sort"))
    tasks = db.session.scalars(
        search_service.ordered(visible_tasks(current_user).where(Task.board_id == board.id), sort)
    ).all()
    task_ids = [task.id for task in tasks]

    # Section 4.1: paused has no column of its own. It sits in Handover
    # with a badge, so nobody has to go looking for stopped work.
    by_column: dict[str, list[Task]] = {status: [] for status, _ in COLUMNS}
    for task in tasks:
        by_column[board_service.column_of(task.status)].append(task)

    # Section 7.3: an unknown ?view= is ignored rather than remembered, so a
    # shared link cannot change what somebody usually sees.
    view = board_service.clean_view(request.args.get("view"), fallback=current_user.board_view)

    return render_template(
        "boards/show.html",
        board=board,
        columns=COLUMNS,
        views=board_service.VIEWS,
        view=view,
        sort=sort,
        tasks=tasks,
        by_column=by_column,
        people=board_service.people_on(tasks),
        workers=_workers(task_ids),
        labels=_labels(task_ids),
        counts=_counts(task_ids),
    )


@bp.post("/boards/<int:board_id>/view")
@login_required
def choose_view(board_id: int):
    """Section 7.3: remember Board, List or Grid for this person.

    A form rather than a link, so the choice is never made by something
    following a URL, and so it still works with no JavaScript at all.
    """
    board = _board_or_404(board_id)
    board_service.remember_view(current_user, request.form.get("view"))
    db.session.commit()
    # Keep the sort: changing how the board is laid out should not quietly
    # change what order it is in.
    sort = search_service.clean_sort(request.form.get("sort"))
    return redirect(url_for("boards.show", board_id=board.id, sort=sort))


# --------------------------------------------------------------------------
# One task: the full page (section 6) and the panel (section 7.4)
# --------------------------------------------------------------------------


def _task_or_404(task_id: int) -> Task:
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
    return task


def _task_context(task: Task) -> dict:
    """Everything both the panel and the full page show (section 7.4)."""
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

    # Sections 7.4.6 to 7.4.8. The first draw comes from the server so the
    # task reads correctly with no JavaScript; after that the browser keeps
    # the three lists up to date from the same JSON the API returns.
    done, total = checklist_service.progress(task.id)

    return {
        "task": task,
        "worker": worker,
        "labels": labels,
        "assignees": assignees,
        # What an admin can choose from without opening the edit form.
        "all_members": (
            db.session.scalars(assignable_members()).all() if is_admin(current_user) else []
        ),
        "all_labels": (
            db.session.scalars(select(Label).order_by(Label.name)).all()
            if is_admin(current_user)
            else []
        ),
        "note": latest_note(task),
        "system_sentence": handover.system_sentence,
        "whatsapp_link": handover.whatsapp_link,
        "may_see_contacts": is_admin(current_user)
        or any(person.id == current_user.id for person in assignees),
        "draft_done": open_session.draft_done if open_session else None,
        "draft_not_done": open_session.draft_not_done if open_session else None,
        "checklist": checklist_service.items_of(task.id),
        "checklist_done": done,
        "checklist_total": total,
        "attachments": attachment_service.attachments_on(task.id),
        "comments": comment_service.conversation(task.id, viewer=current_user),
        "comment_count": comment_service.count_on(task.id),
        "max_file_mb": current_app.config["MAX_ATTACHMENT_BYTES"] // (1024 * 1024),
        "max_files": current_app.config["MAX_ATTACHMENTS_PER_TASK"],
        "may_tick": can_tick_checklist(current_user, task),
        "may_manage_checklist": can_manage_checklist(current_user, task),
        "may_upload": can_upload(current_user, task),
        "may_comment": can_comment(current_user, task),
        "history": db.session.scalars(
            select(TaskEvent)
            .where(TaskEvent.task_id == task.id)
            .order_by(TaskEvent.created_at.desc(), TaskEvent.id.desc())
            .limit(50)
        ).all(),
        "hand_to": [
            {
                "id": person.id,
                "name": person.name,
                # Section 4.4: each marked "On shift" or "Off shift".
                "on_shift": schedule.is_on_shift(person, now=moment),
            }
            for person in assignees
            if worker is not None and person.id != worker.id
        ],
    }


@bp.get("/tasks/<int:task_id>")
@login_required
def task_page(task_id: int):
    """Section 6: a full-page task, for links and phones."""
    task = _task_or_404(task_id)
    return render_template("boards/task.html", panel=False, **_task_context(task))


@bp.get("/tasks/<int:task_id>/panel")
@login_required
def task_panel(task_id: int):
    """Section 7.4: the same task as a fragment, for the sliding panel.

    The panel is the page's content and nothing else: one answer feeds both
    the panel and a full page reload, so the two can never drift apart.
    """
    task = _task_or_404(task_id)
    return render_template("boards/_panel.html", panel=True, **_task_context(task))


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


def _form_context(task: Task | None, board_id: int | None) -> dict:
    """Everything section 7.5 puts on the new and edit form.

    The assignee picker shows each person's shift status, which is a fact
    about this moment rather than about the person, so it is worked out
    here rather than stored.
    """
    moment = now()
    return {
        "task": task,
        "boards": db.session.scalars(
            select(Board).where(Board.archived_at.is_(None)).order_by(Board.name)
        ).all(),
        "members": [
            {
                "person": person,
                "on_shift": schedule.is_on_shift(person, now=moment),
            }
            for person in db.session.scalars(assignable_members())
        ],
        "labels": db.session.scalars(select(Label).order_by(Label.name)).all(),
        "board_id": board_id,
        "chosen_assignees": ([assignee.user_id for assignee in task.assignees] if task else []),
        "chosen_labels": (
            list(db.session.scalars(select(TaskLabel.label_id).where(TaskLabel.task_id == task.id)))
            if task
            else []
        ),
        # Section 7.5 puts the checklist and the files on the form. Both
        # belong to a task that exists, so a new one offers the checklist
        # (which is sent with it) and the files once it has been saved.
        "checklist": checklist_service.items_of(task.id) if task else [],
        "attachments": attachment_service.attachments_on(task.id) if task else [],
        "max_file_mb": current_app.config["MAX_ATTACHMENT_BYTES"] // (1024 * 1024),
        "max_files": current_app.config["MAX_ATTACHMENTS_PER_TASK"],
    }


@bp.get("/tasks/new")
@admin_required
def new_task():
    return render_template(
        "boards/task_form.html", **_form_context(None, request.args.get("board", type=int))
    )


@bp.get("/tasks/<int:task_id>/edit")
@admin_required
def edit_task(task_id: int):
    task = db.session.get(Task, task_id)
    if task is None:
        abort(404)
    return render_template("boards/task_form.html", **_form_context(task, task.board_id))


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
