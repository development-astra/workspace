"""Boards and labels (specification sections 3, 5, 7.3 and 8.3). Admin only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select

from app.extensions import db
from app.models import Board, BoardView, Label, LabelColor, Task, TaskStatus, User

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
    """How many tasks sit in each of the four columns (section 7.3).

    Keyed by column, not by status, so a paused task is counted in Handover
    where a person will actually find it (section 4.1).
    """
    rows = db.session.execute(
        select(Task.status, func.count())
        .where(Task.board_id == board_id, Task.archived_at.is_(None))
        .group_by(Task.status)
    ).all()
    counts = dict.fromkeys((status for status, _ in COLUMNS), 0)
    for status, count in rows:
        counts[column_of(status)] += count
    return counts


@dataclass(frozen=True)
class BoardSummary:
    """One board on the list of boards, as its reader may see it."""

    counts: dict[str, int]
    total: int
    overdue: int
    people: list[User]


def summarise(tasks: list[Task], *, today: date) -> BoardSummary:
    """What the list of boards says about one board (docs/BOARD_DESIGN.md).

    Worked out from the tasks a reader was already given, like ``people_on``,
    so the numbers are the ones they find when they open the board.
    """
    counts = dict.fromkeys((status for status, _ in COLUMNS), 0)
    for task in tasks:
        counts[column_of(task.status)] += 1
    overdue = sum(
        1
        for task in tasks
        if task.due_date and task.due_date < today and task.status != TaskStatus.DONE.value
    )
    return BoardSummary(counts=counts, total=len(tasks), overdue=overdue, people=people_on(tasks))


def people_on(tasks: list[Task]) -> list[User]:
    """Everybody assigned to these tasks, once each, in name order.

    Worked out from the tasks a reader was already given, so a member is
    shown the people they share a task with and learns of nobody else.
    """
    people = {entry.user.id: entry.user for task in tasks for entry in task.assignees}
    return sorted(people.values(), key=lambda person: (person.name.lower(), person.id))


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


def column_of(status: str) -> str:
    """Which of the four columns a status is shown in (section 4.1).

    ``paused`` has no column of its own: it sits in Handover with a Paused
    badge, because it is stopped work that nobody else can pick up.
    """
    if status == TaskStatus.PAUSED.value:
        return TaskStatus.WAITING.value
    return status


def column_count_text(status: str, count: int) -> str:
    """How a column says how much is in it (section 7.3).

    Words rather than a bare number, because "3" beside a heading could be
    anything. An empty column says nothing: its own empty state already
    explains itself, and "0 open tasks" is noise on every new board.
    """
    if count <= 0:
        return ""
    if column_of(status) == TaskStatus.DONE.value:
        return f"{count} completed task" if count == 1 else f"{count} completed tasks"
    return f"{count} open task" if count == 1 else f"{count} open tasks"


#: The view buttons, and the only values ``board_view`` may hold.
#: Order and the "Kanban" label come from docs/BOARD_DESIGN.md, which
#: replaces section 7.3's wording. The stored value is still ``board``:
#: renaming what a person reads is not a reason to migrate a column.
VIEWS = (
    (BoardView.BOARD.value, "Kanban"),
    (BoardView.LIST.value, "List"),
    (BoardView.GRID.value, "Grid"),
)
VIEW_NAMES = tuple(name for name, _ in VIEWS)


def clean_view(value: str | None, *, fallback: str = BoardView.BOARD.value) -> str:
    """A view name from a person, or the fallback if it is not one of ours."""
    choice = (value or "").strip().lower()
    return choice if choice in VIEW_NAMES else fallback


#: Section 7.4 item 9: the history, in words rather than field names.
#: ``record_event`` is the only thing that writes these kinds.
EVENT_SENTENCES = {
    "created": "created this task",
    "edited": "edited this task",
    "moved": "moved this task in its column",
    "archived": "archived this task",
    "restored": "restored this task",
    "started": "started work",
    "handed_over": "handed this task over",
    "auto_handover": "left this task when their shift ended",
    "paused": "stopped work, with nobody else to take it",
    "released": "released this task",
    "reserved": "reserved this task for somebody",
    "opened_to_all": "opened this task to every assignee",
    "completed": "completed this task",
    "reopened": "reopened this task",
    "assignees_changed": "changed who this task is for",
}


def event_sentence(kind: str) -> str:
    """What an entry in the history says. Unknown kinds read plainly."""
    return EVENT_SENTENCES.get(kind, kind.replace("_", " "))


def remember_view(person: User, value: str | None) -> str:
    """Section 7.3: "Remember the last choice per person."

    An unknown name leaves the choice alone rather than resetting it, so a
    stale link or a typed URL cannot quietly change what somebody sees.
    """
    person.board_view = clean_view(value, fallback=person.board_view)
    db.session.flush()
    return person.board_view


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
