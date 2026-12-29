"""CSRF protection (specification section 12).

    CSRF protection on every change, including login and logout. Logout is a
    POST.

The rest of the suite runs with CSRF switched off so the tests stay readable.
These build an application configured the way the real one is, so a mistake
that disabled protection everywhere would be caught here.
"""

from __future__ import annotations

import os
import re

import pytest
from sqlalchemy import text


@pytest.fixture(scope="module")
def csrf_app():
    from app import create_app
    from app.extensions import db

    application = create_app(
        {
            "APP_ENV": "testing",
            "TESTING": True,
            "DATABASE_URL": os.environ.get(
                "TEST_DATABASE_URL",
                "postgresql+psycopg://astra:astra@localhost:5432/astra_tasks_test",
            ),
            "SECRET_KEY": "testing-only",
            "RATELIMIT_ENABLED": False,
            # CSRF deliberately left at its real setting.
        }
    )
    with application.app_context():
        db.session.execute(text("SELECT 1"))
    return application


@pytest.fixture()
def csrf_client(csrf_app):
    return csrf_app.test_client()


def token_from(body: bytes) -> str:
    match = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', body)
    assert match, "No CSRF token in the page"
    return match.group(1).decode()


class TestProtectionIsOn:
    def test_the_default_configuration_enables_csrf(self, csrf_app):
        assert csrf_app.config.get("WTF_CSRF_ENABLED", True) is True

    def test_the_login_page_renders_a_token(self, csrf_client):
        assert b'name="csrf_token"' in csrf_client.get("/login").data


class TestChangesWithoutAToken:
    def test_signing_in_without_a_token_is_refused(self, csrf_client):
        response = csrf_client.post(
            "/login", data={"email": "maria@example.test", "password": "whatever"}
        )
        assert response.status_code == 400

    def test_an_invite_without_a_token_is_refused(self, csrf_client):
        response = csrf_client.post(
            "/invite/anything", data={"password": "x" * 12, "confirm": "x" * 12}
        )
        assert response.status_code == 400

    def test_a_reset_without_a_token_is_refused(self, csrf_client):
        response = csrf_client.post(
            "/reset/anything", data={"password": "x" * 12, "confirm": "x" * 12}
        )
        assert response.status_code == 400

    def test_a_stolen_token_from_another_session_does_not_work(self, csrf_app):
        """The token is bound to the session, not merely to the form."""
        first = csrf_app.test_client()
        second = csrf_app.test_client()

        stolen = token_from(first.get("/login").data)
        response = second.post(
            "/login",
            data={"email": "maria@example.test", "password": "whatever", "csrf_token": stolen},
        )
        assert response.status_code == 400


class TestChangesWithAToken:
    def test_a_valid_token_is_accepted(self, csrf_client):
        """It must fail on the credentials, not on the token."""
        page = csrf_client.get("/login")
        response = csrf_client.post(
            "/login",
            data={
                "email": "nobody@example.test",
                "password": "whatever",
                "csrf_token": token_from(page.data),
            },
        )
        assert response.status_code == 401


class TestHealthChecksAreExempt:
    def test_the_platform_probes_still_work(self, csrf_client):
        """App Platform's health check carries no token."""
        assert csrf_client.get("/healthz").status_code == 200
        assert csrf_client.get("/readyz").status_code == 200
