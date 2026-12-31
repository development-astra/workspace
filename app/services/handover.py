"""Every change of a task's status, in one place (specification section 4).

    Put every transition in `app/services/handover.py`. Web routes, the
    logout page, admin actions and the background worker all call it. No
    other code changes `tasks.status` or closes a work session.
                                                           -- section 4.11

That one sentence is the design. The handover is the product: a shift ends,
a task passes on, and the next person knows what was done and what was not.
Everything that could lose that - two people starting at once, a browser
closed without a word, an admin taking a task back, a member deactivated
mid-call - has to funnel through here, or some path will quietly get it
wrong.

Three habits make the rules hold rather than merely appear to:

* **The database decides who wins.** Every transition begins by locking the
  task row with `SELECT ... FOR UPDATE`, and a partial unique index allows
  only one open work session per task. Two members pressing Start at the
  same moment is settled by PostgreSQL, not by a check-then-act in Python.
* **`now` is always passed in.** Nothing here reads the clock, so a test can
  put a shift end wherever it likes, and the background worker can record a
  session as having ended at the scheduled shift end rather than at the
  later moment it got round to it.
* **A stale lock is nobody's problem to remember.** `settle_if_due` is
  called before any read, start or edit of a task, so a session that expired
  while the worker was down is closed by whoever next looks at the task.

The caller commits. These functions leave a consistent transaction behind
and nothing else, so a route can do several of them at once - releasing
every open task of a member being deactivated, say - and have the whole
thing succeed or fail together.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import select

from app.extensions import db
from app.models import (
    EndReason,
    HandoverNote,
    NoteKind,
    Role,
    Task,
    TaskAssignee,
    TaskStatus,
    User,
    WorkSession,
)
from app.services import notifications, schedule
from app.services.notifications import Kind
from app.services.tasks import record_event

#: Section 4.4: both notes accept 1 to 4,000 characters.
MAX_NOTE = 4000

#: Assumption A7: how long before a shift ends the worker is reminded.
REMINDER_MINUTES = 15

#: Section 4.8, the phrase that goes into the system note for each reason.
_SYSTEM_PHRASES = {
    EndReason.LOGOUT.value: "logged out",
    EndReason.SHIFT_END.value: "ended their shift",
    EndReason.ADMIN_RELEASE.value: "was released from this task",
    EndReason.STOPPED.value: "stopped work on this task",
    EndReason.HANDED_OVER.value: "handed this task on",
}


class HandoverError(Exception):
    """Something about this request breaks a rule in section 4."""


class Conflict(HandoverError):
    """A rule conflict: section 6 answers these with 409."""


class NoteRequired(HandoverError):
    """A handover note is missing or too long: section 6 answers with 400."""


# --------------------------------------------------------------------------
# Reading the world, always under a lock
# --------------------------------------------------------------------------


def _lock_task(task_id: int) -> Task:
    """Take the task row for update, so nothing can change under us.

    Locking the *task* rather than the session is what makes two starts
    mutually exclusive: at the moment of a start there is no session to
    lock yet.
    """
    task = db.session.scalar(select(Task).where(Task.id == task_id).with_for_update())
    if task is None:
        raise Conflict("That task does not exist.")
    return task


def _open_session(task_id: int) -> WorkSession | None:
    return db.session.scalar(
        select(WorkSession)
        .where(WorkSession.task_id == task_id, WorkSession.ended_at.is_(None))
        .with_for_update()
    )


def _person(user_id: int) -> User:
    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        raise Conflict("That person is not available.")
    return user


def _assignee_ids(task_id: int) -> set[int]:
    """Active assignees only: a deactivated person cannot take a task."""
    return set(
        db.session.scalars(
            select(TaskAssignee.user_id)
            .join(User, User.id == TaskAssignee.user_id)
            .where(TaskAssignee.task_id == task_id, User.is_active.is_(True))
        )
    )


def _require_assignee(task: Task, user: User) -> None:
    if user.role == Role.ADMIN.value:
        # Assumption A1: admins manage the work and are not assigned to it.
        raise Conflict("Admins are not assigned tasks, so they cannot work on one.")
    if user.id not in _assignee_ids(task.id):
        raise Conflict("That task is not assigned to you.")


def _require_admin(user: User) -> None:
    if user.role != Role.ADMIN.value:
        raise Conflict("Only an admin can do that.")


# --------------------------------------------------------------------------
# The handover note (section 4.8)
# --------------------------------------------------------------------------


def clean_note(value: str | None) -> str | None:
    """Trim a note. Whitespace does not count as an answer (section 4.4)."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def _require_both(done: str | None, not_done: str | None) -> tuple[str, str]:
    cleaned_done = clean_note(done)
    cleaned_not_done = clean_note(not_done)
    if not cleaned_done or not cleaned_not_done:
        raise NoteRequired(
            "Say what is done and what is not done, so the next person can pick this up."
        )
    for text in (cleaned_done, cleaned_not_done):
        if len(text) > MAX_NOTE:
            raise NoteRequired(f"Keep each note to {MAX_NOTE:,} characters or fewer.")
    return cleaned_done, cleaned_not_done


def system_sentence(note: HandoverNote) -> str:
    """The sentence section 4.8 specifies, built from the stored columns.

    The columns are the record; this is only how they read. Building the
    sentence rather than storing it means a note written before this wording
    changed still says the right thing.
    """
    phrase = _SYSTEM_PHRASES.get(note.reason, "left this task")
    return (
        f"{note.contact_name} {phrase} without leaving a handover note. "
        "Please contact them before continuing."
    )


def whatsapp_link(number: str, message: str = "") -> str:
    """Section 4.8: https://wa.me/{digits only}, with a message if there is one."""
    link = "https://wa.me/" + re.sub(r"\D", "", number or "")
    return f"{link}?text={quote(message, safe='')}" if message else link


def mailto_link(address: str) -> str:
    return f"mailto:{address}"


def _write_note(
    *,
    session: WorkSession,
    worker: User,
    reason: str,
    to_user_id: int | None,
    done: str | None,
    not_done: str | None,
    written: bool,
) -> HandoverNote:
    """The one note for this ended session (section 4.8).

    `written` says the worker filled the form in now. Otherwise the draft on
    the session is used: complete, it becomes the note and is marked "saved
    before leaving"; partial, what they did write is kept inside the system
    note so it is not thrown away.
    """
    done = clean_note(done)
    not_done = clean_note(not_done)

    if written:
        kind = NoteKind.WRITTEN.value
    elif done and not_done:
        kind = NoteKind.DRAFT.value
    else:
        kind = NoteKind.SYSTEM.value

    note = HandoverNote(
        task_id=session.task_id,
        work_session_id=session.id,
        from_user_id=worker.id,
        to_user_id=to_user_id,
        kind=kind,
        reason=reason,
        done_text=done,
        not_done_text=not_done,
        # Copied now, so the note stays true if the profile changes (test 13).
        contact_name=worker.name,
        contact_email=worker.email,
        contact_whatsapp=worker.whatsapp,
    )
    db.session.add(note)
    db.session.flush()
    return note


def _end_session(session: WorkSession, *, reason: str, at: datetime) -> None:
    session.ended_at = at
    session.end_reason = reason
    db.session.flush()


# --------------------------------------------------------------------------
# Where a task lands when a session ends without being completed
# --------------------------------------------------------------------------


def _settle_status(task: Task, *, worker_id: int, reserved_for: int | None) -> None:
    """Section 4.2: waiting when somebody else could take it, else paused.

    "Somebody else" means an active assignee other than the person who has
    just stopped. When there is nobody, the task pauses and stays with them
    (section 4.9) rather than sitting in a column no one can act on.
    """
    if reserved_for is not None:
        task.status = TaskStatus.WAITING.value
        task.reserved_for_id = reserved_for
        return

    others = _assignee_ids(task.id) - {worker_id}
    if others:
        task.status = TaskStatus.WAITING.value
        task.reserved_for_id = None
    else:
        task.status = TaskStatus.PAUSED.value
        task.reserved_for_id = None


# --------------------------------------------------------------------------
# Starting (section 4.3)
# --------------------------------------------------------------------------


def _blocked_as_previous_worker(task: Task, user: User, *, now: datetime) -> bool:
    """Assumption A8 and section 4.10.

    After an *automatic* handover the person who just left may not simply
    take the task straight back: the point of the handover is that someone
    on shift picks it up. They may have it again from their next shift, or
    sooner if an admin reserves it for them, or if they end up the only
    assignee left.
    """
    if task.status != TaskStatus.WAITING.value or task.reserved_for_id is not None:
        return False
    if _assignee_ids(task.id) == {user.id}:
        return False

    last = db.session.scalar(
        select(WorkSession)
        .where(WorkSession.task_id == task.id, WorkSession.ended_at.is_not(None))
        .order_by(WorkSession.ended_at.desc(), WorkSession.id.desc())
        .limit(1)
    )
    if last is None or last.user_id != user.id:
        return False
    if last.end_reason not in (EndReason.LOGOUT.value, EndReason.SHIFT_END.value):
        return False

    # Their next shift is the first one that begins after they left.
    following = schedule.next_window(user, now=last.ended_at)
    return following is not None and now < following[0]


def start_task(task_id: int, member_id: int, *, now: datetime) -> WorkSession:
    """Start or resume work. Section 4.3, in the order it gives.

    The row lock is taken first and held for the whole transaction, so a
    second caller waits here and then finds the task already in progress.
    """
    task = _lock_task(task_id)
    _settle_if_due_locked(task, now=now)

    member = _person(member_id)
    _require_assignee(task, member)

    open_now = _open_session(task.id)
    if open_now is not None:
        if open_now.user_id == member.id:
            return open_now  # Pressing Start twice is not an error.
        worker = db.session.get(User, open_now.user_id)
        raise Conflict(f"{worker.name} started this task a moment ago.")

    if task.status == TaskStatus.DONE.value:
        raise Conflict("That task is already done. An admin can reopen it.")
    if task.status not in (
        TaskStatus.TODO.value,
        TaskStatus.WAITING.value,
        TaskStatus.PAUSED.value,
    ):
        raise Conflict("That task cannot be started from where it is.")

    if task.reserved_for_id is not None and task.reserved_for_id != member.id:
        held_by = db.session.get(User, task.reserved_for_id)
        raise Conflict(f"This task is reserved for {held_by.name}.")

    if task.status == TaskStatus.PAUSED.value and _assignee_ids(task.id) != {member.id}:
        # Section 4.2: a paused task is resumed by its sole assignee. Once
        # somebody else is assigned it becomes waiting and open to them.
        raise Conflict("That task is paused for someone else.")

    if _blocked_as_previous_worker(task, member, now=now):
        raise Conflict(
            "You handed this task over at the end of your shift. "
            "You can take it back on your next shift, "
            "or an admin can give it back to you now."
        )

    session = WorkSession(
        task_id=task.id,
        user_id=member.id,
        started_at=now,
        auto_handover_at=schedule.auto_handover_at(member, now=now),
    )
    db.session.add(session)

    task.status = TaskStatus.IN_PROGRESS.value
    task.reserved_for_id = None
    db.session.flush()

    record_event(task, "started", member, session_id=session.id)
    notifications.notify_all(
        notifications.active_assignee_ids(task.id, excluding=[member.id]),
        kind=Kind.STARTED,
        task_id=task.id,
        data={"worker": member.name, "title": task.title},
        dedupe_key=f"started:{session.id}",
    )
    return session


# --------------------------------------------------------------------------
# Handing over deliberately (section 4.4) and stopping (section 4.9)
# --------------------------------------------------------------------------


def _worker_session(task: Task, member: User) -> WorkSession:
    session = _open_session(task.id)
    if session is None:
        raise Conflict("Nobody is working on this task.")
    if session.user_id != member.id:
        worker = db.session.get(User, session.user_id)
        raise Conflict(f"{worker.name} is working on this task.")
    return session


def hand_over(
    task_id: int,
    member_id: int,
    *,
    to_member_id: int,
    done: str | None,
    not_done: str | None,
    now: datetime,
) -> HandoverNote:
    """Hand the task to a named assignee, with the note section 4.4 requires."""
    task = _lock_task(task_id)
    member = _person(member_id)
    session = _worker_session(task, member)

    # The note is checked before anything changes, so a rejected handover
    # leaves the task exactly where it was (specification test 6).
    done_text, not_done_text = _require_both(done, not_done)

    if to_member_id == member.id:
        raise Conflict("Choose someone else to hand the task to.")
    if to_member_id not in _assignee_ids(task.id):
        raise Conflict("You can only hand this task to another of its assignees.")
    chosen = _person(to_member_id)

    _end_session(session, reason=EndReason.HANDED_OVER.value, at=now)
    note = _write_note(
        session=session,
        worker=member,
        reason=EndReason.HANDED_OVER.value,
        to_user_id=chosen.id,
        done=done_text,
        not_done=not_done_text,
        written=True,
    )

    task.status = TaskStatus.WAITING.value
    task.reserved_for_id = chosen.id
    db.session.flush()

    record_event(task, "handed_over", member, to=chosen.id, note_id=note.id)
    notifications.notify(
        user_id=chosen.id,
        kind=Kind.HANDED_OVER,
        task_id=task.id,
        data={"from": member.name, "title": task.title},
        dedupe_key=f"handed_over:{session.id}",
    )
    return note


def stop_as_sole_assignee(
    task_id: int,
    member_id: int,
    *,
    done: str | None,
    not_done: str | None,
    now: datetime,
) -> HandoverNote:
    """Stop work when there is nobody to hand to (sections 4.2 and 4.9)."""
    task = _lock_task(task_id)
    member = _person(member_id)
    session = _worker_session(task, member)
    done_text, not_done_text = _require_both(done, not_done)

    if _assignee_ids(task.id) != {member.id}:
        raise Conflict("Hand this task to another assignee rather than stopping it.")

    _end_session(session, reason=EndReason.STOPPED.value, at=now)
    note = _write_note(
        session=session,
        worker=member,
        reason=EndReason.STOPPED.value,
        to_user_id=None,
        done=done_text,
        not_done=not_done_text,
        written=True,
    )

    task.status = TaskStatus.PAUSED.value
    task.reserved_for_id = None
    db.session.flush()

    record_event(task, "paused", member, note_id=note.id)
    _tell_admins_it_paused(task, member, session)
    return note


def _tell_admins_it_paused(task: Task, worker: User, session: WorkSession) -> None:
    """Section 4.9: all active admins are notified."""
    notifications.notify_all(
        notifications.active_admin_ids(),
        kind=Kind.PAUSED,
        task_id=task.id,
        data={"worker": worker.name, "title": task.title},
        dedupe_key=f"paused:{session.id}",
    )


def save_draft(
    task_id: int,
    member_id: int,
    *,
    done: str | None,
    not_done: str | None,
    now: datetime,
) -> WorkSession:
    """Autosave the handover note in progress (section 4.4).

    Kept on the work session, so it survives a closed browser and is there
    for the automatic handover to use.
    """
    task = _lock_task(task_id)
    member = _person(member_id)
    session = _worker_session(task, member)

    session.draft_done = (clean_note(done) or "")[:MAX_NOTE] or None
    session.draft_not_done = (clean_note(not_done) or "")[:MAX_NOTE] or None
    db.session.flush()
    return session


# --------------------------------------------------------------------------
# Completing (section 4.2)
# --------------------------------------------------------------------------


def complete_task(task_id: int, actor_id: int, *, now: datetime) -> Task:
    """Finish the task. The worker or an admin, and no handover note."""
    task = _lock_task(task_id)
    _settle_if_due_locked(task, now=now)
    actor = _person(actor_id)

    session = _open_session(task.id)
    if session is None:
        raise Conflict("Start the task before completing it.")

    is_admin = actor.role == Role.ADMIN.value
    if not is_admin and session.user_id != actor.id:
        worker = db.session.get(User, session.user_id)
        raise Conflict(f"{worker.name} is working on this task.")

    # Section 4.8: completion is the one ending with no note.
    _end_session(session, reason=EndReason.COMPLETED.value, at=now)

    task.status = TaskStatus.DONE.value
    task.reserved_for_id = None
    task.completed_at = now
    task.completed_by_id = actor.id
    db.session.flush()

    record_event(task, "completed", actor)
    notifications.notify_all(
        set(notifications.active_admin_ids())
        | set(notifications.active_assignee_ids(task.id, excluding=[actor.id])),
        kind=Kind.COMPLETED,
        task_id=task.id,
        data={"by": actor.name, "title": task.title},
        dedupe_key=f"completed:{session.id}",
    )
    return task


def reopen_task(task_id: int, admin_id: int, *, now: datetime) -> Task:
    """Section 4.2: an admin sends a finished task back to To do."""
    task = _lock_task(task_id)
    admin = _person(admin_id)
    _require_admin(admin)

    if task.status != TaskStatus.DONE.value:
        raise Conflict("Only a finished task can be reopened.")

    task.status = TaskStatus.TODO.value
    task.reserved_for_id = None
    task.completed_at = None
    task.completed_by_id = None
    db.session.flush()

    record_event(task, "reopened", admin)
    return task


# --------------------------------------------------------------------------
# Admin actions (section 4.7)
# --------------------------------------------------------------------------


def _release(
    task: Task,
    session: WorkSession,
    worker: User,
    *,
    reason: str,
    at: datetime,
) -> HandoverNote:
    """End a session that the worker did not end themselves (section 4.8)."""
    _end_session(session, reason=reason, at=at)
    return _write_note(
        session=session,
        worker=worker,
        reason=reason,
        to_user_id=None,
        done=session.draft_done,
        not_done=session.draft_not_done,
        written=False,
    )


def release_task(
    task_id: int,
    admin_id: int,
    *,
    to_member_id: int | None = None,
    now: datetime,
) -> HandoverNote:
    """End the current session and open or reassign the task.

    With `to_member_id` this is section 4.7's Reassign; without it, Release.
    """
    task = _lock_task(task_id)
    admin = _person(admin_id)
    _require_admin(admin)

    session = _open_session(task.id)
    if session is None:
        raise Conflict("Nobody is working on this task.")
    worker = db.session.get(User, session.user_id)

    chosen = None
    if to_member_id is not None:
        if to_member_id not in _assignee_ids(task.id):
            raise Conflict("Assign that person to the task first.")
        chosen = _person(to_member_id)

    note = _release(task, session, worker, reason=EndReason.ADMIN_RELEASE.value, at=now)
    _settle_status(task, worker_id=worker.id, reserved_for=chosen.id if chosen else None)
    db.session.flush()

    record_event(
        task,
        "reassigned" if chosen else "released",
        admin,
        worker=worker.id,
        to=chosen.id if chosen else None,
    )

    if chosen is not None:
        note.to_user_id = chosen.id
        db.session.flush()
        notifications.notify_all(
            {worker.id, chosen.id},
            kind=Kind.REASSIGNED,
            task_id=task.id,
            data={"to": chosen.name, "title": task.title},
            dedupe_key=f"reassigned:{session.id}",
        )
    else:
        # The previous worker, and everyone who can now start.
        notifications.notify_all(
            set(notifications.active_assignee_ids(task.id)) | {worker.id},
            kind=Kind.RELEASED,
            task_id=task.id,
            data={"title": task.title},
            dedupe_key=f"released:{session.id}",
        )
    return note


def reserve_for(task_id: int, admin_id: int, *, to_member_id: int, now: datetime) -> Task:
    """Reserve a waiting task for one assignee, without ending a session."""
    task = _lock_task(task_id)
    admin = _person(admin_id)
    _require_admin(admin)

    if task.status != TaskStatus.WAITING.value:
        raise Conflict("Only a task in the Handover column can be reserved.")
    if to_member_id not in _assignee_ids(task.id):
        raise Conflict("Assign that person to the task first.")

    chosen = _person(to_member_id)
    task.reserved_for_id = chosen.id
    db.session.flush()

    record_event(task, "reserved", admin, to=chosen.id)
    notifications.notify(
        user_id=chosen.id,
        kind=Kind.REASSIGNED,
        task_id=task.id,
        data={"title": task.title},
    )
    return task


def open_to_all(task_id: int, admin_id: int, *, now: datetime) -> Task:
    """Section 4.2: an admin clears a reservation."""
    task = _lock_task(task_id)
    admin = _person(admin_id)
    _require_admin(admin)

    if task.status != TaskStatus.WAITING.value:
        raise Conflict("Only a task in the Handover column can be opened to everyone.")

    task.reserved_for_id = None
    db.session.flush()

    record_event(task, "opened_to_all", admin)
    notifications.notify_all(
        notifications.active_assignee_ids(task.id),
        kind=Kind.RELEASED,
        task_id=task.id,
        data={"title": task.title},
    )
    return task


def release_open_tasks_of(member_id: int, *, actor_id: int | None, now: datetime) -> int:
    """Free every task this member is holding, in one go.

    Section 4.7 asks for this when the worker is removed from a task or
    their account is deactivated: release first, then remove, in one
    transaction. Tasks are locked in ascending id order, as section 4.11
    asks, so two of these running at once cannot deadlock.
    """
    task_ids = sorted(
        db.session.scalars(
            select(WorkSession.task_id).where(
                WorkSession.user_id == member_id, WorkSession.ended_at.is_(None)
            )
        )
    )
    worker = db.session.get(User, member_id)
    actor = db.session.get(User, actor_id) if actor_id else None
    released = 0

    for task_id in task_ids:
        task = _lock_task(task_id)
        session = _open_session(task.id)
        if session is None or session.user_id != member_id:
            continue
        _release(task, session, worker, reason=EndReason.ADMIN_RELEASE.value, at=now)
        _settle_status(task, worker_id=member_id, reserved_for=None)
        db.session.flush()
        record_event(task, "released", actor, worker=member_id)
        notifications.notify_all(
            notifications.active_assignee_ids(task.id, excluding=[member_id]),
            kind=Kind.RELEASED,
            task_id=task.id,
            data={"title": task.title},
            dedupe_key=f"released:{session.id}",
        )
        released += 1
    return released


def after_assignees_changed(
    task_id: int,
    *,
    actor_id: int,
    removed: set[int],
    now: datetime,
) -> None:
    """Keep the status honest when the assignee list changes (section 4.7).

    `app.services.tasks` owns the assignment rows; the consequences for the
    status are a section 4 rule and so belong here. Three of them:

    * removing the current worker releases the task first;
    * removing the person a task is reserved for opens it to everyone left;
    * assigning somebody to a paused task turns it into an open handover.
    """
    task = _lock_task(task_id)
    actor = db.session.get(User, actor_id)

    session = _open_session(task.id)
    if session is not None and session.user_id in removed:
        worker = db.session.get(User, session.user_id)
        _release(task, session, worker, reason=EndReason.ADMIN_RELEASE.value, at=now)
        _settle_status(task, worker_id=worker.id, reserved_for=None)
        db.session.flush()
        record_event(task, "released", actor, worker=worker.id)
        notifications.notify_all(
            notifications.active_assignee_ids(task.id, excluding=[worker.id]),
            kind=Kind.RELEASED,
            task_id=task.id,
            data={"title": task.title},
            dedupe_key=f"released:{session.id}",
        )
        return

    if task.reserved_for_id is not None and task.reserved_for_id in removed:
        task.reserved_for_id = None
        db.session.flush()
        record_event(task, "opened_to_all", actor)
        return

    if task.status == TaskStatus.PAUSED.value and len(_assignee_ids(task.id)) > 1:
        task.status = TaskStatus.WAITING.value
        task.reserved_for_id = None
        db.session.flush()
        record_event(task, "opened_to_all", actor)


# --------------------------------------------------------------------------
# Logging out (section 4.5)
# --------------------------------------------------------------------------


def _tell_everyone_about_an_automatic_handover(
    task: Task, worker: User, session: WorkSession
) -> None:
    """Section 9, with assumption A8's "remaining assignees"."""
    if task.status == TaskStatus.PAUSED.value:
        _tell_admins_it_paused(task, worker, session)
        return

    audience = set(notifications.active_assignee_ids(task.id, excluding=[worker.id]))
    audience |= set(notifications.active_admin_ids())
    notifications.notify_all(
        audience,
        kind=Kind.AUTO_HANDOVER,
        task_id=task.id,
        data={"from": worker.name, "title": task.title},
        dedupe_key=f"auto_handover:{session.id}",
    )


def open_sessions_of(member_id: int) -> list[WorkSession]:
    """Everything this member is holding, oldest first.

    The "Before you go" page (section 4.5) lists these, and the logout
    itself ends them.
    """
    return list(
        db.session.scalars(
            select(WorkSession)
            .where(WorkSession.user_id == member_id, WorkSession.ended_at.is_(None))
            .order_by(WorkSession.task_id)
        )
    )


def end_sessions_for_logout(
    member_id: int,
    notes_by_task: dict[int, tuple[str | None, str | None]] | None = None,
    *,
    now: datetime,
) -> list[HandoverNote]:
    """End every open session this member has, in one transaction.

    Section 4.5: both choices on the "Before you go" page end every open
    session and log the member out together. If any task fails, the caller's
    transaction rolls back and the member stays logged in, which is why this
    raises rather than skipping a task it cannot finish.
    """
    notes_by_task = notes_by_task or {}
    worker = _person(member_id)

    task_ids = sorted(
        db.session.scalars(
            select(WorkSession.task_id).where(
                WorkSession.user_id == member_id, WorkSession.ended_at.is_(None)
            )
        )
    )

    written: list[HandoverNote] = []
    for task_id in task_ids:
        task = _lock_task(task_id)
        session = _open_session(task.id)
        if session is None or session.user_id != member_id:
            continue

        done, not_done = notes_by_task.get(task_id, (None, None))
        done, not_done = clean_note(done), clean_note(not_done)
        supplied = bool(done and not_done)
        if supplied:
            for text in (done, not_done):
                if len(text) > MAX_NOTE:
                    raise NoteRequired(f"Keep each note to {MAX_NOTE:,} characters or fewer.")

        _end_session(session, reason=EndReason.LOGOUT.value, at=now)
        note = _write_note(
            session=session,
            worker=worker,
            reason=EndReason.LOGOUT.value,
            to_user_id=None,
            done=done if supplied else session.draft_done,
            not_done=not_done if supplied else session.draft_not_done,
            written=supplied,
        )
        _settle_status(task, worker_id=member_id, reserved_for=None)
        db.session.flush()

        record_event(task, "auto_handover", None, reason=EndReason.LOGOUT.value)
        _tell_everyone_about_an_automatic_handover(task, worker, session)
        written.append(note)

    return written


# --------------------------------------------------------------------------
# Shift end (sections 4.6 and 10)
# --------------------------------------------------------------------------


def _hand_over_automatically(task: Task, session: WorkSession, *, at: datetime) -> HandoverNote:
    """The shared ending for a session nobody closed by hand."""
    worker = db.session.get(User, session.user_id)
    _end_session(session, reason=EndReason.SHIFT_END.value, at=at)
    note = _write_note(
        session=session,
        worker=worker,
        reason=EndReason.SHIFT_END.value,
        to_user_id=None,
        done=session.draft_done,
        not_done=session.draft_not_done,
        written=False,
    )
    _settle_status(task, worker_id=worker.id, reserved_for=None)
    db.session.flush()

    record_event(task, "auto_handover", None, reason=EndReason.SHIFT_END.value)
    _tell_everyone_about_an_automatic_handover(task, worker, session)
    return note


def _settle_if_due_locked(task: Task, *, now: datetime) -> bool:
    """Close an overdue session on a task that is already locked."""
    session = _open_session(task.id)
    if session is None or session.auto_handover_at > now:
        return False
    # Section 10: the scheduled end is what is recorded, not the moment it
    # was noticed, so a worker that was down for an hour does not pretend
    # the member stayed an hour longer.
    _hand_over_automatically(task, session, at=session.auto_handover_at)
    return True


def settle_if_due(task_id: int, *, now: datetime) -> bool:
    """Section 4.6: check for expiry before any read, start or edit.

    Returns True when a stale lock was cleared, so a caller can tell the
    difference between "nothing to do" and "this task just moved".
    """
    task = _lock_task(task_id)
    return _settle_if_due_locked(task, now=now)


def due_session_ids(*, now: datetime, limit: int = 50) -> list[int]:
    """Open sessions past their handover time (section 10, step 1)."""
    return list(
        db.session.scalars(
            select(WorkSession.id)
            .where(WorkSession.ended_at.is_(None), WorkSession.auto_handover_at <= now)
            .order_by(WorkSession.auto_handover_at)
            .limit(limit)
        )
    )


def expire_session(session_id: int, *, now: datetime) -> bool:
    """Hand over one overdue session. True when it was this caller's to do.

    Section 10 allows two copies of the worker to overlap during a
    deployment, so the task row is taken with `FOR UPDATE SKIP LOCKED`: a
    task another copy is already holding is left to it rather than waited
    for. Everything after the lock is checked again against the database,
    because the other copy may have finished the job while this one was
    reading - which is what "make every step safe to repeat" means here.
    """
    session = db.session.get(WorkSession, session_id)
    if session is None or session.ended_at is not None:
        return False

    # Section 10, step 2: lock the task, then the session.
    task = db.session.scalar(
        select(Task).where(Task.id == session.task_id).with_for_update(skip_locked=True)
    )
    if task is None:
        return False  # Another worker has it; it is their job now.

    db.session.refresh(session)
    if session.ended_at is not None or session.auto_handover_at > now:
        return False

    _hand_over_automatically(task, session, at=session.auto_handover_at)
    return True


def expire_due_sessions(*, now: datetime, limit: int = 50) -> int:
    """Hand over every session whose time has come, in one transaction.

    The worker uses `expire_session` directly so that one failure cannot
    take the rest of a pass with it (section 10). This is the convenient
    form, for a caller that wants the lot to succeed or fail together.
    """
    return sum(
        1
        for session_id in due_session_ids(now=now, limit=limit)
        if expire_session(session_id, now=now)
    )


def send_due_reminders(*, now: datetime, limit: int = 50) -> int:
    """Assumption A7: tell the worker fifteen minutes before the end."""
    window = now + timedelta(minutes=REMINDER_MINUTES)
    sessions = db.session.scalars(
        select(WorkSession)
        .where(
            WorkSession.ended_at.is_(None),
            WorkSession.reminded_at.is_(None),
            WorkSession.auto_handover_at <= window,
            WorkSession.auto_handover_at > now,
        )
        .order_by(WorkSession.auto_handover_at)
        .limit(limit)
    ).all()

    sent = 0
    for session in sessions:
        task = db.session.get(Task, session.task_id)
        notifications.notify(
            user_id=session.user_id,
            kind=Kind.SHIFT_REMINDER,
            task_id=session.task_id,
            data={
                "title": task.title if task else "",
                "ends_at": session.auto_handover_at.isoformat(),
            },
            dedupe_key=f"reminder:{session.id}",
        )
        session.reminded_at = now
        sent += 1
    db.session.flush()
    return sent


def recalculate_open_sessions(member_id: int, *, now: datetime) -> int:
    """Section 4.6: redo the deadlines when shifts or the time zone change."""
    member = db.session.get(User, member_id)
    if member is None:
        return 0

    sessions = db.session.scalars(
        select(WorkSession).where(WorkSession.user_id == member_id, WorkSession.ended_at.is_(None))
    ).all()

    changed = 0
    for session in sessions:
        fresh = schedule.auto_handover_at(member, now=session.started_at)
        if fresh != session.auto_handover_at:
            session.auto_handover_at = fresh
            # The old reminder was for the old time.
            session.reminded_at = None
            changed += 1
    db.session.flush()
    return changed
