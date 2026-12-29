"""Invite and reset tokens (specification sections 7.7, 12, assumption A9)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.models import TokenKind, UserToken
from app.services import tokens
from tests.factories import make_member

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


class TestIssuing:
    def test_an_invite_lasts_seven_days(self, db_session):
        """Section 7.7 / assumption A9."""
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        assert issued.expires_at == NOW + timedelta(days=7)

    def test_a_reset_lasts_one_hour(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.RESET.value, NOW)
        assert issued.expires_at == NOW + timedelta(hours=1)

    def test_only_the_hash_is_stored(self, db_session):
        """Section 12: store only hashes of invite and reset tokens."""
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        db_session.flush()

        stored = db_session.get(UserToken, issued.record.id)
        assert stored.token_hash != issued.plain
        assert issued.plain not in stored.token_hash
        assert len(stored.token_hash) == 64

    def test_two_tokens_are_never_the_same(self, db_session):
        user = make_member()
        first = tokens.issue(user, TokenKind.INVITE.value, NOW)
        second = tokens.issue(user, TokenKind.INVITE.value, NOW)
        assert first.plain != second.plain

    def test_issuing_a_new_token_spends_the_old_one(self, db_session):
        """An older link someone still holds must stop working."""
        user = make_member()
        first = tokens.issue(user, TokenKind.RESET.value, NOW)
        tokens.issue(user, TokenKind.RESET.value, NOW)

        assert tokens.look_up(first.plain, TokenKind.RESET.value, NOW) is None

    def test_an_unknown_kind_is_refused(self, db_session):
        user = make_member()
        try:
            tokens.issue(user, "magic", NOW)
        except ValueError as exc:
            assert "magic" in str(exc)
        else:
            raise AssertionError("An unknown kind should not be accepted")


class TestLookUp:
    def test_a_fresh_token_is_found(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        found = tokens.look_up(issued.plain, TokenKind.INVITE.value, NOW)
        assert found is not None
        assert found.user_id == user.id

    def test_an_unknown_token_is_not_found(self, db_session):
        make_member()
        assert tokens.look_up("not-a-real-token", TokenKind.INVITE.value, NOW) is None

    def test_an_empty_token_is_not_found(self, db_session):
        assert tokens.look_up("", TokenKind.INVITE.value, NOW) is None

    def test_an_invite_cannot_be_used_as_a_reset(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        assert tokens.look_up(issued.plain, TokenKind.RESET.value, NOW) is None

    def test_an_expired_invite_is_not_found(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        later = NOW + timedelta(days=7, seconds=1)
        assert tokens.look_up(issued.plain, TokenKind.INVITE.value, later) is None

    def test_an_invite_is_still_good_just_before_it_expires(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        later = NOW + timedelta(days=7) - timedelta(seconds=1)
        assert tokens.look_up(issued.plain, TokenKind.INVITE.value, later) is not None

    def test_an_expired_reset_is_not_found(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.RESET.value, NOW)
        later = NOW + timedelta(hours=1, seconds=1)
        assert tokens.look_up(issued.plain, TokenKind.RESET.value, later) is None

    def test_a_token_for_a_deactivated_account_is_not_found(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        user.is_active = False
        db_session.flush()
        assert tokens.look_up(issued.plain, TokenKind.INVITE.value, NOW) is None


class TestSpending:
    def test_a_token_works_once(self, db_session):
        """Section 12: tokens work once."""
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)

        found = tokens.look_up(issued.plain, TokenKind.INVITE.value, NOW)
        assert found is not None
        tokens.spend(found, NOW)
        db_session.flush()

        assert tokens.look_up(issued.plain, TokenKind.INVITE.value, NOW) is None

    def test_spending_records_when(self, db_session):
        user = make_member()
        issued = tokens.issue(user, TokenKind.INVITE.value, NOW)
        tokens.spend(issued.record, NOW)
        assert issued.record.used_at == NOW


class TestLinks:
    def test_an_invite_link_points_at_the_invite_page(self):
        link = tokens.link_for("https://astra.test", TokenKind.INVITE.value, "abc")
        assert link == "https://astra.test/invite/abc"

    def test_a_reset_link_points_at_the_reset_page(self):
        link = tokens.link_for("https://astra.test/", TokenKind.RESET.value, "abc")
        assert link == "https://astra.test/reset/abc"
