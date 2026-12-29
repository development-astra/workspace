"""The handover feed (specification section 7.6).

    A feed of handover notes the person is allowed to see, newest first,
    with filters for "Waiting for pickup" and "System notes". Each shows
    the task, who left it, who it is for, what is done and what is not.

"Allowed to see" is the only rule in this file, and it is not a new one:
a note belongs to a task, so the notes a person may read are the notes on
the tasks `visible_tasks(user)` returns. Section 3 is therefore kept by
building on that query rather than by restating it.

Section 4.8 adds one more thing: the contact buttons on a system note are
for admins and that task's assignees. The feed asks the same question the
task panel does, so the two can never disagree.
"""

from __future__ import annotations

from sqlalchemy import Select, select

from app.extensions import db
from app.models import HandoverNote, NoteKind, Task, TaskAssignee, TaskStatus, User
from app.services.permissions import is_admin, visible_tasks

#: Section 7.6's two filters, in the order it names them.
FILTERS = (
    ("waiting", "Waiting for pickup"),
    ("system", "System notes"),
)
FILTER_NAMES = dict(FILTERS)

PAGE = 50


def clean_filters(values) -> list[str]:
    """Which filters are on. Anything unknown is simply not one of them."""
    wanted = {value for value in (values or []) if value in FILTER_NAMES}
    return [name for name, _ in FILTERS if name in wanted]


def notes_for(user, *, filters: list[str] | None = None, limit: int = PAGE) -> Select:
    """The notes this person may read, newest first.

    `visible_tasks` is a select of Task, so it is used as a subquery of
    ids: one place decides what a person can see, and this is not a
    second one.
    """
    on = clean_filters(filters)

    visible = visible_tasks(user).with_only_columns(Task.id)
    query = (
        select(HandoverNote)
        .join(Task, Task.id == HandoverNote.task_id)
        .where(HandoverNote.task_id.in_(visible))
    )

    if "waiting" in on:
        # Section 4.1: waiting is "stopped, and ready for another
        # assignee". A paused task is not waiting for anybody but the
        # person who paused it, so it is not in this filter.
        query = query.where(Task.status == TaskStatus.WAITING.value)
    if "system" in on:
        query = query.where(HandoverNote.kind == NoteKind.SYSTEM.value)

    return query.order_by(HandoverNote.created_at.desc(), HandoverNote.id.desc()).limit(limit)


def rows_for(user, *, filters: list[str] | None = None, limit: int = PAGE) -> list[dict]:
    """The feed, with everything each line needs already looked up.

    Done in one pass rather than per note, so a feed of fifty does not
    become fifty-one queries in a template.
    """
    notes = list(db.session.scalars(notes_for(user, filters=filters, limit=limit)))
    if not notes:
        return []

    task_ids = {note.task_id for note in notes}
    tasks = {
        task.id: task for task in db.session.scalars(select(Task).where(Task.id.in_(task_ids)))
    }

    people_ids = {note.from_user_id for note in notes}
    people_ids |= {note.to_user_id for note in notes if note.to_user_id}
    people = {
        person.id: person
        for person in db.session.scalars(select(User).where(User.id.in_(people_ids or {0})))
    }

    mine = {
        task_id
        for (task_id,) in db.session.execute(
            select(TaskAssignee.task_id).where(
                TaskAssignee.task_id.in_(task_ids), TaskAssignee.user_id == user.id
            )
        )
    }
    admin = is_admin(user)

    return [
        {
            "note": note,
            "task": tasks.get(note.task_id),
            "from_person": people.get(note.from_user_id),
            "to_person": people.get(note.to_user_id) if note.to_user_id else None,
            # Section 4.8: contact details for admins and this task's
            # assignees, nobody else.
            "may_see_contacts": admin or note.task_id in mine,
        }
        for note in notes
    ]
