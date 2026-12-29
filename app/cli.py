"""Command line entry points (specification section 13).

`create-admin` prompts and never accepts a password as an argument, so the
password cannot end up in a shell history or a process listing.
`seed-demo` refuses to run in production.
`worker` is the background process from section 10, built in step 6.
"""

from __future__ import annotations

import logging
import sys
import zoneinfo
from datetime import UTC, datetime, time

import click
from flask import Flask, current_app
from flask.cli import with_appcontext

from app.extensions import db

log = logging.getLogger(__name__)


def _fail(message: str) -> None:
    click.secho(message, fg="red", err=True)
    sys.exit(1)


def register_cli(app: Flask) -> None:
    app.cli.add_command(create_admin)
    app.cli.add_command(seed_demo)
    app.cli.add_command(worker)


@click.command("create-admin")
@click.option("--name", default=None, help="Skip the prompt for the name.")
@click.option("--email", default=None, help="Skip the prompt for the email address.")
@click.option("--whatsapp", default=None, help="Skip the prompt for the WhatsApp number.")
@click.option("--timezone", default=None, help="Skip the prompt for the time zone.")
@with_appcontext
def create_admin(name, email, whatsapp, timezone) -> None:
    """Create an administrator. The password is always prompted for."""
    from app.models import Role, Theme, User
    from app.people.forms import E164
    from app.services.emails import InvalidEmail, normalise_email
    from app.services.passwords import PasswordRejected, hash_password, validate_password

    name = (name or click.prompt("Name", type=str)).strip()

    try:
        email = normalise_email(email or click.prompt("Email", type=str))
    except InvalidEmail as exc:
        _fail(str(exc))

    whatsapp = (
        whatsapp or click.prompt("WhatsApp number, with country code (e.g. +15550100123)")
    ).strip()
    if not E164.match(whatsapp):
        _fail("Use the full number with country code, for example +15550100123.")

    timezone = (timezone or click.prompt("Time zone (IANA name)", default="UTC")).strip()
    try:
        zoneinfo.ZoneInfo(timezone)
    except Exception:
        _fail(f"{timezone!r} is not a known IANA time zone.")

    if db.session.scalar(db.select(User).where(User.email == email)) is not None:
        _fail(f"A user with the email {email} already exists.")

    # Never taken as an argument: section 13.
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    try:
        validate_password(password, name=name, email=email)
    except PasswordRejected as exc:
        _fail(str(exc))

    user = User(
        name=name,
        email=email,
        whatsapp=whatsapp,
        password_hash=hash_password(password),
        role=Role.ADMIN.value,
        timezone=timezone,
        theme=Theme.AUTO.value,
        is_active=True,
        auth_version=1,
    )
    db.session.add(user)
    db.session.commit()

    click.secho(f"Created administrator {name} <{email}>.", fg="green")


DEMO_MEMBERS = (
    (
        "Maria Santos",
        "maria@example.test",
        "+15550100123",
        "Europe/Lisbon",
        [(0, "09:00", "17:00"), (1, "09:00", "17:00"), (2, "09:00", "17:00")],
    ),
    (
        "Daniel Okafor",
        "daniel@example.test",
        "+15550100124",
        "Africa/Lagos",
        [(2, "22:00", "06:00"), (3, "22:00", "06:00")],
    ),
    (
        "Noor Haddad",
        "noor@example.test",
        "+15550100125",
        "Asia/Amman",
        [(4, "13:00", "21:00"), (5, "13:00", "21:00")],
    ),
)


@click.command("seed-demo")
@with_appcontext
def seed_demo() -> None:
    """Fill a development database with demo people. Never in production."""
    from app.models import Role, Shift, Theme, User
    from app.services.passwords import hash_password

    config = current_app.config.get("CONFIG_OBJECT")
    if config is not None and config.is_production:
        _fail("seed-demo refuses to run in production.")

    demo_password = "demo-ratchet-finch"
    created = 0

    if db.session.scalar(db.select(User).where(User.email == "admin@example.test")) is None:
        db.session.add(
            User(
                name="Demo Admin",
                email="admin@example.test",
                whatsapp="+15550100100",
                password_hash=hash_password(demo_password),
                role=Role.ADMIN.value,
                timezone="UTC",
                theme=Theme.AUTO.value,
                is_active=True,
                auth_version=1,
            )
        )
        created += 1

    for name, email, whatsapp, timezone, shifts in DEMO_MEMBERS:
        if db.session.scalar(db.select(User).where(User.email == email)) is not None:
            continue
        member = User(
            name=name,
            email=email,
            whatsapp=whatsapp,
            password_hash=hash_password(demo_password),
            role=Role.MEMBER.value,
            timezone=timezone,
            theme=Theme.AUTO.value,
            is_active=True,
            auth_version=1,
        )
        db.session.add(member)
        db.session.flush()
        for weekday, start, end in shifts:
            start_hour, start_minute = (int(part) for part in start.split(":"))
            end_hour, end_minute = (int(part) for part in end.split(":"))
            db.session.add(
                Shift(
                    user_id=member.id,
                    weekday=weekday,
                    start_time=time(start_hour, start_minute),
                    end_time=time(end_hour, end_minute),
                )
            )
        created += 1

    db.session.commit()

    if created:
        click.secho(f"Added {created} demo people. Password: {demo_password}", fg="green")
    else:
        click.secho("The demo people are already here.", fg="yellow")

    click.secho("Demo boards and tasks arrive with step 4 of the build order.", fg="yellow")


@click.command("worker")
@click.option(
    "--interval",
    type=float,
    default=None,
    help="Seconds between sweeps. Section 10 says 30, which is the default.",
)
@click.option("--once", is_flag=True, help="Do one sweep and exit. Useful for a check.")
@with_appcontext
def worker(interval: float | None, once: bool) -> None:
    """Run the background handover worker (specification section 10).

    This is a separate process. Never start it inside Gunicorn: two web
    workers would each run their own loop.
    """
    from app import worker as background

    if once:
        result = background.run_once(now=now())
        click.secho(
            f"Handed over {result.handed_over}, reminded {result.reminded}, "
            f"swept {result.swept}, failed {result.failed}.",
            fg="green" if not result.failed else "yellow",
        )
        return

    stopping = background.Stopping()
    stopping.listen()
    click.secho("Handover worker running. Press Ctrl-C to stop.", fg="green")
    background.run_forever(
        interval=interval if interval is not None else background.INTERVAL_SECONDS,
        stopping=stopping,
    )
    click.secho("Handover worker stopped.", fg="yellow")


def now() -> datetime:
    return datetime.now(UTC)
