"""Command line entry points (specification section 13).

`create-admin` prompts and never accepts a password as an argument, so the
password cannot end up in a shell history or a process listing.
`seed-demo` refuses to run in production.
`worker` is the background process from section 10; it is registered here but
implemented in step 6.
"""

from __future__ import annotations

import logging
import sys
import zoneinfo

import click
from flask import Flask
from flask.cli import with_appcontext

from app.extensions import db, password_hasher

log = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 12


def _fail(message: str) -> None:
    click.secho(message, fg="red", err=True)
    sys.exit(1)


def register_cli(app: Flask) -> None:
    app.cli.add_command(create_admin)
    app.cli.add_command(seed_demo)
    app.cli.add_command(worker)


@click.command("create-admin")
@with_appcontext
def create_admin() -> None:
    """Create the first administrator. Prompts for every value."""
    from app.models import Role, Theme, User

    name = click.prompt("Name", type=str).strip()
    email = click.prompt("Email", type=str).strip().lower()
    whatsapp = click.prompt("WhatsApp number, with country code (e.g. +15550100123)").strip()
    timezone = click.prompt("Time zone (IANA name)", default="UTC").strip()

    try:
        zoneinfo.ZoneInfo(timezone)
    except Exception:
        _fail(f"{timezone!r} is not a known IANA time zone.")

    if db.session.query(User).filter(User.email == email).first():
        _fail(f"A user with the email {email} already exists.")

    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if len(password) < MIN_PASSWORD_LENGTH:
        _fail(f"The password must be at least {MIN_PASSWORD_LENGTH} characters.")

    user = User(
        name=name,
        email=email,
        whatsapp=whatsapp,
        password_hash=password_hasher.hash(password),
        role=Role.ADMIN.value,
        timezone=timezone,
        theme=Theme.AUTO.value,
        is_active=True,
        auth_version=1,
    )
    db.session.add(user)
    db.session.commit()

    click.secho(f"Created administrator {name} <{email}>.", fg="green")


@click.command("seed-demo")
@with_appcontext
def seed_demo() -> None:
    """Fill an empty development database with demo data."""
    from flask import current_app

    config = current_app.config.get("CONFIG_OBJECT")
    if config is not None and config.is_production:
        _fail("seed-demo refuses to run in production.")

    click.secho(
        "Demo data arrives with the people and boards steps (specification "
        "section 16, steps 3 and 4).",
        fg="yellow",
    )


@click.command("worker")
@with_appcontext
def worker() -> None:
    """Run the background handover worker (specification section 10)."""
    _fail("The background worker is built in step 6 of the build order (specification section 16).")
