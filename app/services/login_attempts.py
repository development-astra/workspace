"""Login throttling, counted in PostgreSQL (specification section 12).

    Limit login attempts by IP and by account. Store counts in PostgreSQL, or
    accept per-process limits and record that choice in docs/DECISIONS.md.

Counts live in the database rather than in a process, so every web process
shares them and a restart does not reset them (decision D5).

The account limit is the tighter of the two: it stops someone working through
a password list against one person. The address limit is looser, because an
office shares one address, but stops a sweep across many accounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select

from app.extensions import db
from app.models import LoginAttempt

#: How far back a failure counts against someone.
WINDOW = timedelta(minutes=15)

#: Failures allowed in the window before the account is held.
MAX_PER_ACCOUNT = 5

#: Failures allowed in the window from one address.
MAX_PER_ADDRESS = 20

#: Rows older than this are swept away by the background worker.
RETENTION = timedelta(days=1)

SCOPE_ACCOUNT = "account"
SCOPE_ADDRESS = "address"


@dataclass(frozen=True)
class Throttle:
    """The answer to "may this attempt proceed?"."""

    allowed: bool
    scope: str | None = None
    retry_after_seconds: int = 0

    @property
    def message(self) -> str:
        minutes = max(1, round(self.retry_after_seconds / 60))
        return (
            "Too many sign-in attempts. Try again in "
            f"{minutes} minute{'s' if minutes != 1 else ''}."
        )


def _normalise_account(email: str | None) -> str:
    return (email or "").strip().lower()


def _count_since(scope: str, key: str, since: datetime) -> int:
    return (
        db.session.scalar(
            select(func.count())
            .select_from(LoginAttempt)
            .where(
                LoginAttempt.scope == scope,
                LoginAttempt.scope_key == key,
                LoginAttempt.created_at > since,
            )
        )
        or 0
    )


def _oldest_since(scope: str, key: str, since: datetime) -> datetime | None:
    return db.session.scalar(
        select(func.min(LoginAttempt.created_at)).where(
            LoginAttempt.scope == scope,
            LoginAttempt.scope_key == key,
            LoginAttempt.created_at > since,
        )
    )


def check(email: str | None, address: str | None, now: datetime) -> Throttle:
    """May this sign-in attempt proceed?

    Call before checking the password, so a held account costs an attacker a
    request rather than a hash comparison.
    """
    since = now - WINDOW

    for scope, key, limit in (
        (SCOPE_ACCOUNT, _normalise_account(email), MAX_PER_ACCOUNT),
        (SCOPE_ADDRESS, (address or "").strip(), MAX_PER_ADDRESS),
    ):
        if not key:
            continue
        if _count_since(scope, key, since) >= limit:
            oldest = _oldest_since(scope, key, since)
            # The hold lifts when the oldest failure leaves the window.
            retry_after = WINDOW - (now - oldest) if oldest else WINDOW
            return Throttle(
                allowed=False,
                scope=scope,
                retry_after_seconds=max(1, int(retry_after.total_seconds())),
            )

    return Throttle(allowed=True)


def record_failure(email: str | None, address: str | None, now: datetime) -> None:
    """Count one failed attempt against both the account and the address."""
    account = _normalise_account(email)
    if account:
        db.session.add(LoginAttempt(scope=SCOPE_ACCOUNT, scope_key=account, created_at=now))
    if address:
        db.session.add(LoginAttempt(scope=SCOPE_ADDRESS, scope_key=address.strip(), created_at=now))


def record_success(email: str | None, address: str | None, now: datetime) -> None:
    """Clear the account's failures.

    The address keeps its history: one person signing in correctly should not
    wipe the record of a sweep coming from the same address.
    """
    account = _normalise_account(email)
    if account:
        db.session.execute(
            delete(LoginAttempt).where(
                LoginAttempt.scope == SCOPE_ACCOUNT,
                LoginAttempt.scope_key == account,
            )
        )


def purge_old(now: datetime) -> int:
    """Delete attempts older than the retention period. Returns how many."""
    result = db.session.execute(
        delete(LoginAttempt).where(LoginAttempt.created_at < now - RETENTION)
    )
    return result.rowcount or 0
