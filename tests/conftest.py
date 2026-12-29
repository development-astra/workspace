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
def app(tmp_path_factory):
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
            # Section 11: uploads go to a throwaway folder, never the one a
            # developer's own `flask run` is using.
            "LOCAL_STORAGE_DIR": str(tmp_path_factory.mktemp("uploads")),
        }
    )

    _keep_login_per_request(application)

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


def _keep_login_per_request(application) -> None:
    """Give each test request its own view of who is signed in.

    Flask-Login caches the current user on `g`, which belongs to the
    application context. A real server pushes a fresh application context for
    every request, so the cache never outlives one request.

    The fixtures below hold one application context open for a whole test, so
    that `db_session` stays usable in the test body. Flask reuses an existing
    application context rather than pushing another, so without this the cached
    user would survive from one request to the next — and a test signing in as
    an admin after a member would silently still be the member.

    Clearing the cache at the start of every request restores the behaviour a
    real server has. It belongs here, in the tests, and not in the application.
    """
    from flask import g

    @application.before_request
    def _forget_the_cached_user() -> None:
        g.pop("_login_user", None)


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


@pytest.fixture()
def signed_in(app, db_session):
    """Sign a user in through the real login form, as a person would.

    Going through the form rather than poking the session proves the password,
    the auth_version pin and the cookie all line up.
    """
    from tests.factories import DEFAULT_PASSWORD

    def _sign_in(user, password: str = DEFAULT_PASSWORD):
        db_session.commit()
        client = app.test_client()
        response = client.post(
            "/login",
            data={"email": user.email, "password": password},
            follow_redirects=False,
        )
        assert response.status_code == 302, (
            f"Signing {user.email} in failed with {response.status_code}"
        )
        return client

    return _sign_in
