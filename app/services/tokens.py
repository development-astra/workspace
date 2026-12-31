"""Invite and reset links (specification sections 7.7, 12 and assumption A9).

    Version 1 does not send email. Adding a person creates a one-time invite
    link that the admin copies and sends... Invites expire after 7 days and
    resets after 1 hour.                                        -- A9 / 7.7

    Store only hashes of invite and reset tokens. Tokens work once.
                                                                -- section 12

The plain token is returned once, when it is created, and never stored. If the
admin loses the link, the only remedy is to issue a new one — which is the
point.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select

from app.extensions import db
from app.models import TokenKind, User, UserToken

#: 32 bytes of randomness, URL-safe. Long enough that guessing is hopeless.
TOKEN_BYTES = 32

INVITE_LIFETIME = timedelta(days=7)
RESET_LIFETIME = timedelta(hours=1)

LIFETIMES = {
    TokenKind.INVITE.value: INVITE_LIFETIME,
    TokenKind.RESET.value: RESET_LIFETIME,
}


def lifetime_words(kind: str) -> str:
    """How long a link lasts, as a person would say it: "7 days", "1 hour"."""
    lifetime = LIFETIMES[kind]
    count, unit = (lifetime.days, "day") if lifetime.days else (lifetime.seconds // 3600, "hour")
    return f"{count} {unit}{'' if count == 1 else 's'}"


@dataclass(frozen=True)
class IssuedToken:
    """A freshly created token. `plain` is shown once and never stored."""

    plain: str
    record: UserToken

    @property
    def expires_at(self) -> datetime:
        return self.record.expires_at


def hash_token(plain: str) -> str:
    """SHA-256 of the token.

    A password hash would be wrong here: these are 256-bit random strings, not
    guessable secrets, so stretching buys nothing and would make every link
    click expensive. What matters is that the database never holds the usable
    value.
    """
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def issue(user: User, kind: str, now: datetime, *, invalidate_existing: bool = True) -> IssuedToken:
    """Create a token of *kind* for *user*.

    Earlier unused tokens of the same kind are spent, so a password reset
    cannot be completed with an older link someone still has.
    """
    if kind not in LIFETIMES:
        raise ValueError(f"Unknown token kind {kind!r}")

    if invalidate_existing:
        for existing in db.session.scalars(
            select(UserToken).where(
                UserToken.user_id == user.id,
                UserToken.kind == kind,
                UserToken.used_at.is_(None),
            )
        ):
            existing.used_at = now

    plain = secrets.token_urlsafe(TOKEN_BYTES)
    record = UserToken(
        user_id=user.id,
        kind=kind,
        token_hash=hash_token(plain),
        expires_at=now + LIFETIMES[kind],
    )
    db.session.add(record)
    db.session.flush()
    return IssuedToken(plain=plain, record=record)


def look_up(plain: str, kind: str, now: datetime) -> UserToken | None:
    """Return the usable token matching *plain*, or None.

    None covers every failure — unknown, wrong kind, expired, already used, or
    belonging to a deactivated account — so a caller cannot accidentally tell
    them apart for a visitor.
    """
    if not plain:
        return None

    record = db.session.scalar(
        select(UserToken).where(
            UserToken.token_hash == hash_token(plain),
            UserToken.kind == kind,
        )
    )
    if record is None:
        return None
    if record.used_at is not None:
        return None
    if record.expires_at <= now:
        return None

    user = db.session.get(User, record.user_id)
    if user is None or not user.is_active:
        return None

    return record


def spend(record: UserToken, now: datetime) -> None:
    """Mark the token used. Section 12: tokens work once."""
    record.used_at = now


def link_for(base_url: str, kind: str, plain: str) -> str:
    """The URL the admin copies and sends (assumption A9)."""
    path = "invite" if kind == TokenKind.INVITE.value else "reset"
    return f"{base_url.rstrip('/')}/{path}/{plain}"
