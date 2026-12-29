"""Password rules (specification section 12).

Hash passwords with Argon2id. Minimum 12 characters, and reject common
passwords.
"""

from __future__ import annotations

import pytest

from app.services.passwords import (
    MIN_LENGTH,
    PasswordRejected,
    check_password,
    hash_password,
    is_common,
    validate_password,
    verify_password,
)


class TestLength:
    def test_the_minimum_is_twelve(self):
        assert MIN_LENGTH == 12

    @pytest.mark.parametrize("password", ["", "short", "elevenchars"])
    def test_a_short_password_is_rejected(self, password):
        with pytest.raises(PasswordRejected) as exc:
            validate_password(password)
        assert "12" in str(exc.value)

    def test_twelve_characters_is_enough_on_its_own(self):
        validate_password("ratchet-finch-dune")

    def test_a_long_password_is_not_truncated(self):
        """Argon2 has no bcrypt-style 72-byte limit; prove it end to end."""
        long_password = "correct horse battery staple " * 10
        stored = hash_password(long_password)
        assert verify_password(stored, long_password)
        assert not verify_password(stored, long_password[:-1])


class TestCommonPasswords:
    @pytest.mark.parametrize(
        "password",
        ["password", "123456", "qwerty", "letmein", "monkey", "iloveyou"],
    )
    def test_the_obvious_ones_are_known(self, password):
        assert is_common(password)

    def test_an_unusual_passphrase_is_not_common(self):
        assert not is_common("ratchet-finch-dune")

    @pytest.mark.parametrize(
        "password",
        [
            "password1234",  # long enough, still "password"
            "PASSWORD1234",  # case does not hide it
            "Password2026",  # the year does not hide it
            "p@ssword2026",  # nor does a substitution
            "P@ssw0rd!2026",  # nor several
            "qwerty123456",
            "iloveyou2026",
            "monkey!!!!!!!",
        ],
    )
    def test_a_common_word_dressed_up_is_still_rejected(self, password):
        assert len(password) >= MIN_LENGTH, "the length rule must not be what catches it"
        with pytest.raises(PasswordRejected):
            validate_password(password)

    def test_a_passphrase_containing_a_common_word_is_allowed(self):
        """Rejecting every password containing 'password' would be useless."""
        validate_password("my password is a herd of elephants")


class TestObviousPatterns:
    @pytest.mark.parametrize(
        "password",
        ["aaaaaaaaaaaa", "ababababababab", "123456789012", "abcdefghijkl"],
    )
    def test_a_trivial_pattern_is_rejected(self, password):
        assert len(password) >= MIN_LENGTH
        with pytest.raises(PasswordRejected):
            validate_password(password)


class TestPersonalDetails:
    def test_a_password_containing_the_name_is_rejected(self):
        with pytest.raises(PasswordRejected):
            validate_password("MariaSantos2026", name="Maria Santos")

    def test_a_password_containing_the_email_name_is_rejected(self):
        with pytest.raises(PasswordRejected):
            validate_password("maria.santos-is-here", email="maria.santos@example.test")

    def test_an_unrelated_password_passes_the_same_checks(self):
        validate_password(
            "ratchet-finch-dune", name="Maria Santos", email="maria.santos@example.test"
        )


class TestCheckPassword:
    """check_password collects problems instead of raising, for forms."""

    def test_a_good_password_has_no_problems(self):
        assert check_password("ratchet-finch-dune") == []

    def test_problems_are_returned_as_readable_sentences(self):
        problems = check_password("short")
        assert problems
        assert all(problem[0].isupper() and problem.endswith(".") for problem in problems)


class TestHashing:
    """Section 12: Argon2id."""

    def test_a_hash_is_argon2id(self):
        assert hash_password("ratchet-finch-dune").startswith("$argon2id$")

    def test_the_hash_does_not_contain_the_password(self):
        stored = hash_password("ratchet-finch-dune")
        assert "ratchet" not in stored

    def test_the_same_password_hashes_differently_each_time(self):
        """A per-password salt, so equal passwords are not visibly equal."""
        assert hash_password("ratchet-finch-dune") != hash_password("ratchet-finch-dune")

    def test_the_right_password_verifies(self):
        assert verify_password(hash_password("ratchet-finch-dune"), "ratchet-finch-dune")

    def test_the_wrong_password_does_not(self):
        assert not verify_password(hash_password("ratchet-finch-dune"), "something else")

    def test_verifying_against_no_hash_is_false_not_an_error(self):
        """A user who has not accepted their invite yet has no hash."""
        assert not verify_password(None, "ratchet-finch-dune")
        assert not verify_password("", "ratchet-finch-dune")

    def test_a_corrupt_hash_is_false_not_an_error(self):
        assert not verify_password("not-a-hash", "ratchet-finch-dune")
