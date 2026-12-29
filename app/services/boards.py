"""Boards and labels (specification sections 3, 5, 7.3 and 8.3). Admin only."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from app.extensions import db
from app.models import Board, Label, LabelColor, Task, TaskStatus, User

BOARD_NAME_MAX = 120
LABEL_NAME_MAX = 60


class BoardError(ValueError):
    """A change the specification does not allow."""


# --------------------------------------------------------------------------
# Boards
# --------------------------------------------------------------------------


def clean_board_name(value: str | None, *, excluding: int | None = None) -> str:
    name = (value or "").strip()
    if not name:
        raise BoardError("Give the board a name.")
    if len(name) > BOARD_NAME_MAX:
        raise BoardError(f"A board name can be at most {BOARD_NAME_MAX} characters.")

    query = select(func.count()).select_from(Board).where(func.lower(Board.name) == name.lower())
    if excluding is not None:
        query = query.where(Board.id != excluding)
    if db.session.scalar(query):
        raise BoardError(f"There is already a board called {name}.")

    return name


def create_board(*, name: str, description: str | None, actor: User) -> Board:
    board = Board(
        name=clean_board_name(name),
        description=(description or "").strip() or None,
        created_by=actor.id,
    )
    db.session.add(board)
    db.session.flush()
    return board


def update_board(board: Board, *, name: str, description: str | None) -> Board:
    board.name = clean_board_name(name, excluding=board.id)
    board.description = (description or "").strip() or None
    db.session.flush()
    return board


def archive_board(board: Board, *, now: datetime) -> Board:
    """Archiving hides the board. Its tasks keep their own state."""
    if board.archived_at is not None:
        raise BoardError("That board is already archived.")

    unfinished = db.session.scalar(
        select(func.count())
        .select_from(Task)
        .where(
            Task.board_id == board.id,
            Task.archived_at.is_(None),
            Task.status != TaskStatus.DONE.value,
        )
    )
    if unfinished:
        raise BoardError(
            f"{board.name} still has {unfinished} unfinished "
            f"task{'s' if unfinished != 1 else ''}. Finish or archive them first."
        )

    board.archived_at = now
    db.session.flush()
    return board


def restore_board(board: Board) -> Board:
    board.archived_at = None
    db.session.flush()
    return board


def task_counts(board_id: int) -> dict[str, int]:
    """How many tasks sit in each of the four columns (section 7.3)."""
    rows = db.session.execute(
        select(Task.status, func.count())
        .where(Task.board_id == board_id, Task.archived_at.is_(None))
        .group_by(Task.status)
    ).all()
    counts = dict.fromkeys((status.value for status in TaskStatus), 0)
    for status, count in rows:
        counts[status] = count
    return counts


# --------------------------------------------------------------------------
# Labels
# --------------------------------------------------------------------------

#: Section 8.3: eight named colours, and no others.
LABEL_COLORS = tuple(color.value for color in LabelColor)

#: Section 4.1 and assumption A3: the same four columns on every board, named
#: once so a card, a page and a heading can never disagree.
COLUMNS = (
    (TaskStatus.TODO.value, "To do"),
    (TaskStatus.IN_PROGRESS.value, "In progress"),
    (TaskStatus.WAITING.value, "Handover"),
    (TaskStatus.DONE.value, "Done"),
)
STATUS_LABELS = dict(COLUMNS)


def status_label(status: str) -> str:
    """What a column is called where a person can read it."""
    return STATUS_LABELS.get(status, status.replace("_", " ").capitalize())


def clean_label_name(value: str | None, *, excluding: int | None = None) -> str:
    name = (value or "").strip()
    if not name:
        raise BoardError("Give the label a name.")
    if len(name) > LABEL_NAME_MAX:
        raise BoardError(f"A label name can be at most {LABEL_NAME_MAX} characters.")

    query = select(func.count()).select_from(Label).where(func.lower(Label.name) == name.lower())
    if excluding is not None:
        query = query.where(Label.id != excluding)
    if db.session.scalar(query):
        raise BoardError(f"There is already a label called {name}.")

    return name


def clean_label_color(value: str | None) -> str:
    if value not in LABEL_COLORS:
        raise BoardError("Choose one of the eight label colours.")
    return value


def create_label(*, name: str, color: str) -> Label:
    label = Label(name=clean_label_name(name), color=clean_label_color(color))
    db.session.add(label)
    db.session.flush()
    return label


def update_label(label: Label, *, name: str, color: str) -> Label:
    label.name = clean_label_name(name, excluding=label.id)
    label.color = clean_label_color(color)
    db.session.flush()
    return label


def delete_label(label: Label) -> None:
    """Deleting a label removes it from every task that carries it."""
    from app.models import TaskLabel

    db.session.query(TaskLabel).filter(TaskLabel.label_id == label.id).delete()
    db.session.delete(label)
    db.session.flush()
