"""Time, in one place (specification section 11).

Everything is stored in UTC and shown in the reader's own time zone. The
rules take ``now`` as an argument so a test can choose the moment; only the
edges of the application call :func:`utc_now`.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: Used when a person has no time zone yet, or has a stale one.
FALLBACK = "UTC"


def utc_now() -> datetime:
    """The current moment, always aware and always UTC."""
    return datetime.now(UTC)


def zone_for(user: object | None) -> tzinfo:
    """The reader's time zone, falling back to UTC rather than failing."""
    name = getattr(user, "timezone", None) or FALLBACK
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(FALLBACK)


def to_local(moment: datetime, user: object | None) -> datetime:
    """Move an instant into the reader's time zone."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone_for(user))


def local_time(moment: datetime, pattern: str = "%d %b %Y, %H:%M") -> str:
    """The template filter: an instant as the signed-in person's clock had it.

    No zone is named beside it, because it is the reader's own.
    """
    from flask_login import current_user

    return to_local(moment, current_user).strftime(pattern)


def ago(moment: datetime, now: datetime | None = None) -> str:
    """How long since, as short as it can be said: "5m", "3h", "2d".

    After a week it is the reader's own date. ``ago`` in
    ``app/static/js/text.js`` is its twin.
    """
    from flask_login import current_user

    now = now or utc_now()
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 1:
        return "Just now"
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h"
    if minutes < 7 * 24 * 60:
        return f"{minutes // (24 * 60)}d"
    return to_local(moment, current_user).strftime("%d %b %Y")


def today_for(user: object | None, now: datetime | None = None) -> date:
    """The reader's own calendar date, which decides what counts as overdue."""
    return to_local(now or utc_now(), user).date()
