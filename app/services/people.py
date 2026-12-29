"""Creating and changing people (specification sections 7.7, 12 and 4.7).

Section 4.7's task-related guards — releasing a worker's open tasks before
removing or deactivating them — belong to the handover service in step 5.
This module owns the rules that stand on their own, including the one in
section 12 that there must always be an active admin.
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
    for spec in specs:
        db.session.add(
            Shift(
                user_id=user.id,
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
    )


def update_person(
    user: User,
    *,
    name: str,
    email: str,
    whatsapp: str,
    role: str,
    timezone: str,
    shifts: list[ShiftSpec],
) -> None:
    email = email.strip().lower()
    if email_taken(email, excluding=user.id):
        raise PeopleError(f"Someone already uses {email}.")

    if role != Role.ADMIN.value:
        assert_not_last_admin(user, action="change their role")

    timezone_changed = user.timezone != timezone

    user.name = name.strip()
    user.email = email
    user.whatsapp = whatsapp.strip()
    user.role = role
    user.timezone = timezone

    _apply_shifts(user, shifts)

    if timezone_changed:
        # Section 4.6: recalculate open sessions when an admin edits that
        # member's shifts or time zone. The recalculation lives in the
        # handover service, which arrives in step 6.
        pass


def deactivate(user: User, *, now: datetime) -> None:
    """Section 7.7 and 12.

    Section 4.7 also requires the person's open tasks to be released first,
    and a replacement chosen when they are a sole assignee. That is part of
    the handover service and is wired in at step 5; until tasks exist there is
    nothing to release.
    """
    assert_not_last_admin(user, action="deactivate them")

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
    )
