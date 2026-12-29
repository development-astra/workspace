"""Builders for test data.

Kept out of conftest so tests can import exactly what they use.
"""

from __future__ import annotations

from datetime import time

from app.extensions import db
from app.models import Role, Shift, Theme, User
from app.services.passwords import hash_password

DEFAULT_PASSWORD = "ratchet-finch-dune"


def make_user(
    *,
    name: str = "Test Person",
    email: str = "person@example.test",
    whatsapp: str = "+15550100123",
    role: str = Role.MEMBER.value,
    timezone: str = "UTC",
    password: str | None = DEFAULT_PASSWORD,
    is_active: bool = True,
    theme: str = Theme.AUTO.value,
    shifts: list[tuple[int, str, str]] | None = None,
) -> User:
    user = User(
        name=name,
        email=email.lower(),
        whatsapp=whatsapp,
        role=role,
        timezone=timezone,
        theme=theme,
        is_active=is_active,
        auth_version=1,
        password_hash=hash_password(password) if password else None,
    )
    db.session.add(user)
    db.session.flush()

    for weekday, start, end in shifts or []:
        start_hour, start_minute = (int(part) for part in start.split(":"))
        end_hour, end_minute = (int(part) for part in end.split(":"))
        db.session.add(
            Shift(
                user_id=user.id,
                weekday=weekday,
                start_time=time(start_hour, start_minute),
                end_time=time(end_hour, end_minute),
            )
        )
    db.session.flush()
    return user


def make_admin(**kwargs) -> User:
    kwargs.setdefault("name", "Admin Person")
    kwargs.setdefault("email", "admin@example.test")
    kwargs.setdefault("role", Role.ADMIN.value)
    return make_user(**kwargs)


def make_member(**kwargs) -> User:
    kwargs.setdefault("shifts", [(0, "09:00", "17:00")])
    return make_user(**kwargs)
