"""Shared test fixtures.

Tests run against a real PostgreSQL database. Specification section 2 forbids
SQLite here because the locking rules depend on PostgreSQL behaviour.

The schema is built by running the migrations, not `create_all`, so every test
run also proves that a migration from an empty database works.
"""

from __future__ import annotations

import os

import pytest
from dotenv import load_dotenv
from flask_migrate import upgrade as alembic_upgrade
from sqlalchemy import text

load_dotenv(override=False)

DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://astra:astra@localhost:5432/astra_tasks_test"


def test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or DEFAULT_TEST_DATABASE_URL
    if "sqlite" in url:
        raise RuntimeError("Tests require PostgreSQL. SQLite is not supported.")
    return url


@pytest.fixture(scope="session")
def app():
    """One application for the whole session, with a migrated schema."""
    from app import create_app

    application = create_app(
        {
            "APP_ENV": "testing",
            "TESTING": True,
            "DATABASE_URL": test_database_url(),
            "SECRET_KEY": "testing-only",
            "WTF_CSRF_ENABLED": False,
            "RATELIMIT_ENABLED": False,
        }
    )

    with application.app_context():
        from app.extensions import db

        # Start from genuinely nothing, so the migration is exercised in full.
        db.session.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        db.session.execute(text("CREATE SCHEMA public"))
        db.session.commit()
        db.session.remove()
        db.engine.dispose()

        alembic_upgrade()

    yield application


@pytest.fixture()
def db_session(app):
    """A clean database for each test.

    Every table is truncated rather than dropped, so the migrated schema is
    built once per session but no test can see another test's rows.
    """
    from app.extensions import db

    with app.app_context():
        tables = [
            table.name for table in db.metadata.sorted_tables if table.name != "alembic_version"
        ]
        if tables:
            quoted = ", ".join(f'"{name}"' for name in tables)
            db.session.execute(text(f"TRUNCATE {quoted} RESTART IDENTITY CASCADE"))
            db.session.commit()
        yield db.session
        db.session.rollback()
        db.session.remove()


@pytest.fixture()
def client(app):
    return app.test_client()
