"""Health endpoints and security headers (sections 6, 12 and 15)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError


class TestHealthz:
    def test_healthz_reports_the_process_is_alive(self, client):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.get_json()["status"] == "ok"

    def test_healthz_does_not_touch_the_database(self, client):
        """App Platform must still see a live process when the database is down."""
        with patch("app.health.db.session.execute") as execute:
            response = client.get("/healthz")
        assert response.status_code == 200
        execute.assert_not_called()


class TestReadyz:
    def test_readyz_reports_the_database_is_reachable(self, client):
        response = client.get("/readyz")
        assert response.status_code == 200
        body = response.get_json()
        assert body["status"] == "ok"
        assert body["database"] == "ok"

    def test_readyz_reports_503_when_the_database_is_unreachable(self, client):
        with patch(
            "app.health.db.session.execute",
            side_effect=OperationalError("SELECT 1", {}, Exception("down")),
        ):
            response = client.get("/readyz")
        assert response.status_code == 503
        assert response.get_json()["database"] == "unreachable"


class TestSecurityHeaders:
    """Section 12."""

    @pytest.fixture()
    def response(self, client):
        return client.get("/healthz")

    def test_content_security_policy_uses_a_nonce(self, response):
        csp = response.headers["Content-Security-Policy"]
        assert "nonce-" in csp
        assert "frame-ancestors 'none'" in csp
        assert "object-src 'none'" in csp

    def test_the_nonce_changes_between_requests(self, client):
        first = client.get("/healthz").headers["Content-Security-Policy"]
        second = client.get("/healthz").headers["Content-Security-Policy"]
        assert first != second

    def test_nosniff_is_set(self, response):
        assert response.headers["X-Content-Type-Options"] == "nosniff"

    def test_referrer_policy_is_strict(self, response):
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def test_framing_is_denied(self, response):
        assert response.headers["X-Frame-Options"] == "DENY"

    def test_hsts_is_absent_outside_production(self, response):
        assert "Strict-Transport-Security" not in response.headers
