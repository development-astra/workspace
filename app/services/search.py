"""Searching and sorting the tasks a person can see (section 7.1).

The top bar has one search box and one sort control, and both have to mean
the same thing wherever they are used. They are therefore written once,
here, as two small changes to the query `visible_tasks(user)` already
returns - never as a second way of listing tasks. A member searching still
finds only their own tasks, because the query they are refining is theirs.

Searching is on the title and the description. A label or a person's name
is a filter rather than a search, and section 7 asks for neither in
version 1.
"""

from __future__ import annotations

from sqlalchemy import Select, case, func, or_, select

from app.extensions import db
from app.models import Board, Priority, Task, TaskStatus
from app.services.permissions import visible_boards, visible_tasks

QUERY_MAX = 100

#: The sorts the top bar offers, in the order it offers them.
SORTS = (
    ("board", "Board order"),
    ("due", "Due date"),
    ("priority", "Priority"),
    ("updated", "Recently changed"),
    ("title", "Title"),
)
SORT_NAMES = dict(SORTS)
DEFAULT_SORT = "board"

#: Section 8.3's order, most urgent first. A string column cannot be sorted
#: into this by itself, so the order is spelled out.
_PRIORITY_RANK = case(
    {
        Priority.URGENT.value: 0,
        Priority.HIGH.value: 1,
        Priority.NORMAL.value: 2,
        Priority.LOW.value: 3,
    },
    value=Task.priority,
    else_=4,
)


def clean_query(value: str | None) -> str:
    """What was typed, trimmed. Too long is cut rather than refused.

    Somebody pasting a whole sentence into the box should get the search
    they meant, not an error about a limit they never knew existed.
    """
    return " ".join((value or "").split())[:QUERY_MAX]


def clean_sort(value: str | None) -> str:
    """An unknown sort is the default, never an error (section 7.3's rule
    for views, applied to the same kind of thing)."""
    return value if value in SORT_NAMES else DEFAULT_SORT


def _like(text: str) -> str:
    """Escape what LIKE would otherwise read as a pattern."""
    for character in ("\\", "%", "_"):
        text = text.replace(character, f"\\{character}")
    return f"%{text}%"


def matching(query: Select, text: str) -> Select:
    """Narrow a task query to what somebody typed.

    Case is ignored, and so is where in the words it falls: people look for
    "harbour" and mean "Chase the Harbour Lane invoice".
    """
    if not text:
        return query
    pattern = _like(text)
    return query.where(
        or_(
            Task.title.ilike(pattern, escape="\\"),
            Task.description.ilike(pattern, escape="\\"),
        )
    )


def ordered(query: Select, sort: str) -> Select:
    """Put a task query in the order the sort control names.

    Every sort ends with the task's id, so a list never shuffles between
    two requests that are otherwise the same.
    """
    if sort == "due":
        # No date means no deadline, so those sit at the end rather than
        # ahead of everything, which is what NULLs would do by default.
        return query.order_by(Task.due_date.is_(None), Task.due_date, Task.id)
    if sort == "priority":
        return query.order_by(_PRIORITY_RANK, Task.due_date.is_(None), Task.due_date, Task.id)
    if sort == "updated":
        return query.order_by(Task.updated_at.desc(), Task.id.desc())
    if sort == "title":
        return query.order_by(func.lower(Task.title), Task.id)
    return query.order_by(Task.position, Task.id)


def search(
    user,
    *,
    text: str = "",
    sort: str = DEFAULT_SORT,
    board_id: int | None = None,
    include_done: bool = True,
) -> Select:
    """The tasks this person can see, narrowed and ordered.

    Built on `visible_tasks`, so section 3 holds without being restated:
    a member searching the whole app still only ever finds their own work.
    """
    query = matching(visible_tasks(user), clean_query(text))
    if board_id is not None:
        query = query.where(Task.board_id == board_id)
    if not include_done:
        query = query.where(Task.status != TaskStatus.DONE.value)
    return ordered(query, clean_sort(sort))


def boards_for_picker(user) -> list[Board]:
    """The boards the top bar's picker offers, in name order."""
    return list(db.session.scalars(visible_boards(user).order_by(Board.name)))


def count(query: Select) -> int:
    """How many a query would return, without fetching any of them."""
    return db.session.scalar(select(func.count()).select_from(query.subquery())) or 0
