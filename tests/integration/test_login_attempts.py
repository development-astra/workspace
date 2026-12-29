"""Login throttling (specification section 12, decision D5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.models import LoginAttempt
from app.services.login_attempts import (
    MAX_PER_ACCOUNT,
    MAX_PER_ADDRESS,
    WINDOW,
    check,
    purge_old,
    record_failure,
    record_success,
)

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
EMAIL = "maria@example.test"
ADDRESS = "203.0.113.7"


def fail(times: int, now=NOW, email=EMAIL, address=ADDRESS) -> None:
    for offset in range(times):
        record_failure(email, address, now + timedelta(seconds=offset))


class TestAllowedByDefault:
    def test_a_first_attempt_is_allowed(self, db_session):
        assert check(EMAIL, ADDRESS, NOW).allowed

    def test_a_few_failures_still_allow_another_try(self, db_session):
        fail(MAX_PER_ACCOUNT - 1)
        assert check(EMAIL, ADDRESS, NOW).allowed


class TestAccountLimit:
    def test_the_account_is_held_after_too_many_failures(self, db_session):
        fail(MAX_PER_ACCOUNT)
        result = check(EMAIL, ADDRESS, NOW)
        assert not result.allowed
        assert result.scope == "account"

    def test_the_hold_names_how_long_to_wait(self, db_session):
        fail(MAX_PER_ACCOUNT)
        result = check(EMAIL, ADDRESS, NOW)
        assert 0 < result.retry_after_seconds <= WINDOW.total_seconds()
        assert "Try again in" in result.message

    def test_the_hold_lifts_once_the_window_passes(self, db_session):
        fail(MAX_PER_ACCOUNT)
        later = NOW + WINDOW + timedelta(seconds=1)
        assert check(EMAIL, ADDRESS, later).allowed

    def test_the_hold_follows_the_account_not_the_address(self, db_session):
        """Switching address must not reset the count (section 12)."""
        fail(MAX_PER_ACCOUNT)
        assert not check(EMAIL, "198.51.100.9", NOW).allowed

    def test_another_account_from_the_same_address_is_unaffected(self, db_session):
        fail(MAX_PER_ACCOUNT)
        assert check("other@example.test", ADDRESS, NOW).allowed

    def test_the_email_is_matched_regardless_of_case_or_spaces(self, db_session):
        fail(MAX_PER_ACCOUNT)
        assert not check("  MARIA@Example.Test ", ADDRESS, NOW).allowed


class TestAddressLimit:
    def test_an_address_is_held_after_a_sweep(self, db_session):
        """Different accounts, one address: the address limit catches it."""
        for index in range(MAX_PER_ADDRESS):
            record_failure(f"person{index}@example.test", ADDRESS, NOW)
        result = check("fresh@example.test", ADDRESS, NOW)
        assert not result.allowed
        assert result.scope == "address"

    def test_another_address_is_unaffected(self, db_session):
        for index in range(MAX_PER_ADDRESS):
            record_failure(f"person{index}@example.test", ADDRESS, NOW)
        assert check("fresh@example.test", "198.51.100.9", NOW).allowed

    def test_the_address_limit_is_looser_than_the_account_limit(self):
        """An office shares one address; one person does not share an account."""
        assert MAX_PER_ADDRESS > MAX_PER_ACCOUNT


class TestSuccess:
    def test_signing_in_clears_the_account(self, db_session):
        fail(MAX_PER_ACCOUNT - 1)
        record_success(EMAIL, ADDRESS, NOW)
        db_session.flush()
        assert check(EMAIL, ADDRESS, NOW).allowed
        remaining = db_session.query(LoginAttempt).filter_by(scope="account").count()
        assert remaining == 0

    def test_signing_in_does_not_clear_the_address(self, db_session):
        """One correct sign-in should not erase evidence of a sweep."""
        for index in range(MAX_PER_ADDRESS):
            record_failure(f"person{index}@example.test", ADDRESS, NOW)
        record_success("person0@example.test", ADDRESS, NOW)
        db_session.flush()
        assert not check("fresh@example.test", ADDRESS, NOW).allowed


class TestHousekeeping:
    def test_old_rows_are_swept_away(self, db_session):
        fail(3, now=NOW - timedelta(days=2))
        fail(2, now=NOW)
        db_session.flush()

        removed = purge_old(NOW)
        db_session.flush()

        assert removed == 6  # three old attempts, each counted twice
        assert db_session.query(LoginAttempt).count() == 4

    def test_sweeping_keeps_attempts_inside_the_window(self, db_session):
        fail(MAX_PER_ACCOUNT)
        db_session.flush()
        purge_old(NOW)
        db_session.flush()
        assert not check(EMAIL, ADDRESS, NOW).allowed


class TestMissingValues:
    def test_a_missing_email_does_not_crash(self, db_session):
        record_failure(None, ADDRESS, NOW)
        assert check(None, ADDRESS, NOW).allowed

    def test_a_missing_address_does_not_crash(self, db_session):
        record_failure(EMAIL, None, NOW)
        assert check(EMAIL, None, NOW).allowed

    def test_counts_live_in_postgresql_not_in_the_process(self, db_session):
        """Decision D5: shared by every web process, surviving a restart.

        Reading the rows back through a second, independent connection is what
        proves the count is in the database and not in this process's memory.
        """
        from sqlalchemy import create_engine, text

        fail(MAX_PER_ACCOUNT)
        db_session.commit()

        # str(url) masks the password; the second connection needs the real one.
        url = db_session.get_bind().engine.url.render_as_string(hide_password=False)
        engine = create_engine(url)
        try:
            with engine.connect() as other_connection:
                count = other_connection.execute(
                    text(
                        "SELECT count(*) FROM login_attempts "
                        "WHERE scope = 'account' AND scope_key = :key"
                    ),
                    {"key": EMAIL},
                ).scalar()
        finally:
            engine.dispose()

        assert count == MAX_PER_ACCOUNT
