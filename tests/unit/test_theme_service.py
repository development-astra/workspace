"""Theme resolution (specification section 8.5)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.theme import DEFAULT_THEME, normalise, theme_for_request


class TestNormalise:
    @pytest.mark.parametrize("value", ["light", "dark", "auto"])
    def test_the_three_choices_are_kept(self, value):
        assert normalise(value) == value

    @pytest.mark.parametrize("value", [None, "", "sepia", "Light", "DARK", "1"])
    def test_anything_else_falls_back_to_auto(self, value):
        assert normalise(value) == DEFAULT_THEME

    def test_auto_is_the_default(self):
        assert DEFAULT_THEME == "auto"


class TestThemeForRequest:
    def test_a_signed_out_visitor_gets_the_cookie(self):
        """So the login page matches the person's choice (section 8.5)."""
        assert theme_for_request("dark", None) == "dark"

    def test_a_signed_out_visitor_with_no_cookie_gets_auto(self):
        assert theme_for_request(None, None) == "auto"

    def test_the_profile_wins_over_the_cookie(self):
        user = SimpleNamespace(is_authenticated=True, theme="light")
        assert theme_for_request("dark", user) == "light"

    def test_an_anonymous_user_object_falls_back_to_the_cookie(self):
        user = SimpleNamespace(is_authenticated=False, theme=None)
        assert theme_for_request("dark", user) == "dark"

    def test_an_unknown_profile_theme_falls_back_to_the_cookie(self):
        user = SimpleNamespace(is_authenticated=True, theme="sepia")
        assert theme_for_request("dark", user) == "dark"
