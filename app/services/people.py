"""Creating and changing people (specification sections 7.7, 12 and 4.7).

Section 4.7's task-related guards — releasing a worker's open tasks before
removing or deactivating them — are rules about a task's status, so the
decisions belong to `app.services.handover`. This module calls it at the two
moments that matter, and otherwise owns the rules that stand on their own,
including the one in section 12 that there must always be an active admin.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from app.extensions import db
from app.models import Role, Shift, TokenKind, User
from app.services import tokens
from app.services.shifts import ShiftSpec, validate_shift_set


class PeopleError(ValueError):
    """A change that section 7.7 or 12 does not allow."""


class LastAdmin(PeopleError):
    """Section 12: prevent removing or demoting the last active admin."""


@dataclass(frozen=True)
class InviteLink:
    user: User
    url: str
    expires_at: datetime
    #: A TokenKind: a first password, or a new one.
    kind: str

    @property
    def message(self) -> str:
        """What the admin sends with it. Plain words, ready to change."""
        purpose = (
            "This is your link to join Astra Tasks and choose a password"
            if self.kind == TokenKind.INVITE.value
            else "This is your link to choose a new Astra Tasks password"
        )
        return (
            f"Hi {self.user.name}. {purpose}: {self.url}\n\n"
            f"It works once, for {tokens.lifetime_words(self.kind)}. Please keep it to yourself."
        )


def active_admin_count(excluding: int | None = None) -> int:
    query = (
        select(func.count())
        .select_from(User)
        .where(User.role == Role.ADMIN.value, User.is_active.is_(True))
    )
    if excluding is not None:
        query = query.where(User.id != excluding)
    return db.session.scalar(query) or 0


def assert_not_last_admin(user: User, *, action: str) -> None:
    """Section 12: there must always be one active admin left."""
    if user.role != Role.ADMIN.value or not user.is_active:
        return
    if active_admin_count(excluding=user.id) == 0:
        raise LastAdmin(
            f"{user.name} is the only active admin. Make someone else an admin before you {action}."
        )


def email_taken(email: str, *, excluding: int | None = None) -> bool:
    query = select(func.count()).select_from(User).where(User.email == email.strip().lower())
    if excluding is not None:
        query = query.where(User.id != excluding)
    return bool(db.session.scalar(query))


def _apply_shifts(user: User, specs: list[ShiftSpec]) -> None:
    validate_shift_set(specs, require_at_least_one=user.role == Role.MEMBER.value)

    user.shifts.clear()
    db.session.flush()
    # Appended to the relationship rather than added to the session, so
    # `user.shifts` is right for the rest of this transaction. Anything that
    # reads it afterwards - recalculating open sessions, for one - would
    # otherwise see a member with no shifts at all.
    for spec in specs:
        user.shifts.append(
            Shift(
                weekday=spec.weekday,
                start_time=spec.start_time,
                end_time=spec.end_time,
            )
        )
    db.session.flush()


def create_person(
    *,
    name: str,
    email: str,
    whatsapp: str,
    role: str,
    timezone: str,
    shifts: list[ShiftSpec],
    created_by: User,
    base_url: str,
    now: datetime,
) -> InviteLink:
    """Add a person and return the one-time invite link (assumption A9)."""
    email = email.strip().lower()
    if email_taken(email):
        raise PeopleError(f"Someone already uses {email}.")

    user = User(
        name=name.strip(),
        email=email,
        whatsapp=whatsapp.strip(),
        role=role,
        timezone=timezone,
        # No password until the invite is accepted (section 5).
        password_hash=None,
        is_active=True,
        auth_version=1,
    )
    db.session.add(user)
    db.session.flush()

    _apply_shifts(user, shifts)

    issued = tokens.issue(user, TokenKind.INVITE.value, now)
    return InviteLink(
        user=user,
        url=tokens.link_for(base_url, TokenKind.INVITE.value, issued.plain),
        expires_at=issued.expires_at,
        kind=TokenKind.INVITE.value,
    )


def _shift_set(user: User) -> set[tuple[int, object, object]]:
    return {(shift.weekday, shift.start_time, shift.end_time) for shift in user.shifts}


def update_person(
    user: User,
    *,
    name: str,
    email: str,
    whatsapp: str,
    role: str,
    timezone: str,
    shifts: list[ShiftSpec],
    now: datetime | None = None,
) -> None:
    email = email.strip().lower()
    if email_taken(email, excluding=user.id):
        raise PeopleError(f"Someone already uses {email}.")

    if role != Role.ADMIN.value:
        assert_not_last_admin(user, action="change their role")

    timezone_changed = user.timezone != timezone
    shifts_changed = _shift_set(user) != {
        (spec.weekday, spec.start_time, spec.end_time) for spec in shifts
    }

    user.name = name.strip()
    user.email = email
    user.whatsapp = whatsapp.strip()
    user.role = role
    user.timezone = timezone

    _apply_shifts(user, shifts)

    # Section 4.6: recalculate open sessions when an admin edits that
    # member's shifts or time zone, so a deadline set under the old pattern
    # does not hand the task over at the wrong moment.
    from app.services import handover

    if timezone_changed or shifts_changed:
        handover.recalculate_open_sessions(user.id, now=now)


def sole_assignee_of(user: User) -> list[str]:
    """Unfinished tasks this person is the only assignee of (section 4.7).

    Deactivating them would leave the task with nobody who can work on it,
    so the admin is asked to choose a replacement first.
    """
    from app.models import Task, TaskAssignee, TaskStatus

    others = (
        select(func.count())
        .select_from(TaskAssignee)
        .join(User, User.id == TaskAssignee.user_id)
        .where(
            TaskAssignee.task_id == Task.id,
            TaskAssignee.user_id != user.id,
            User.is_active.is_(True),
        )
        .scalar_subquery()
    )
    return list(
        db.session.scalars(
            select(Task.title)
            .join(TaskAssignee, TaskAssignee.task_id == Task.id)
            .where(
                TaskAssignee.user_id == user.id,
                Task.status != TaskStatus.DONE.value,
                Task.archived_at.is_(None),
                others == 0,
            )
            .order_by(Task.title)
        )
    )


def deactivate(user: User, *, actor: User | None = None, now: datetime) -> None:
    """Section 7.7, 12 and 4.7, all in one transaction.

    Section 4.7 asks for the person's open tasks to be released before they
    go, and for a replacement to be chosen when they are a sole assignee.
    Both happen here so a half-done deactivation cannot leave a task locked
    to somebody who can no longer sign in.
    """
    assert_not_last_admin(user, action="deactivate them")

    stranded = sole_assignee_of(user)
    if stranded:
        listed = ", ".join(stranded[:3])
        more = f" and {len(stranded) - 3} more" if len(stranded) > 3 else ""
        raise PeopleError(
            f"Assign someone else to {listed}{more} first, "
            f"so the work does not stop when {user.name} goes."
        )

    from app.services import handover

    handover.release_open_tasks_of(user.id, actor_id=actor.id if actor else None, now=now)

    user.is_active = False
    # Section 5: deactivation ends every session they have open.
    user.auth_version += 1

    for token in user.tokens:
        if token.used_at is None:
            token.used_at = now


def reactivate(user: User) -> None:
    user.is_active = True


def issue_reset(user: User, *, base_url: str, now: datetime) -> InviteLink:
    """A password reset link the admin copies and sends (assumption A9)."""
    kind = TokenKind.INVITE.value if user.password_hash is None else TokenKind.RESET.value
    issued = tokens.issue(user, kind, now)
    return InviteLink(
        user=user,
        url=tokens.link_for(base_url, kind, issued.plain),
        expires_at=issued.expires_at,
        kind=kind,
    )
