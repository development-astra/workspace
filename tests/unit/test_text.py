"""Section 12: "plain text with line breaks and safe links".

The rule has two halves that pull against each other — everything a
person types is escaped, and yet a web address they typed becomes a link
— so each half is checked here on its own.
"""

from __future__ import annotations

import pytest
from markupsafe import Markup

from app.services.text import initials, linked


class TestEverythingIsEscaped:
    @pytest.mark.parametrize(
        ("typed", "shown"),
        [
            ("<script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"),
            ("Tom & Jerry", "Tom &amp; Jerry"),
            ('He said "no"', "He said &#34;no&#34;"),
            ("5 < 6", "5 &lt; 6"),
            ("<img src=x onerror=alert(1)>", "&lt;img src=x onerror=alert(1)&gt;"),
        ],
    )
    def test_markup_is_shown_as_text(self, typed, shown):
        assert str(linked(typed)) == shown

    def test_the_result_is_markup_so_jinja_does_not_escape_it_twice(self):
        assert isinstance(linked("plain"), Markup)

    def test_nothing_in_is_nothing_out(self):
        assert str(linked(None)) == ""
        assert str(linked("")) == ""

    def test_line_breaks_are_left_to_the_stylesheet(self):
        """`<br>` would be markup. `white-space: pre-wrap` is not."""
        assert str(linked("one\ntwo")) == "one\ntwo"


class TestAddressesBecomeLinks:
    def test_an_http_address_is_linked(self):
        out = str(linked("See https://example.test/page for more"))
        assert '<a href="https://example.test/page"' in out
        assert ">https://example.test/page</a>" in out
        assert out.startswith("See ")
        assert out.endswith(" for more")

    def test_the_link_cannot_reach_back_through_the_opener(self):
        out = str(linked("https://example.test"))
        assert 'rel="noopener noreferrer nofollow"' in out
        assert 'target="_blank"' in out

    def test_two_addresses_are_both_linked(self):
        out = str(linked("https://one.test and https://two.test"))
        assert out.count("<a href=") == 2

    def test_a_full_stop_after_an_address_stays_in_the_sentence(self):
        out = str(linked("Try https://example.test/page."))
        assert '<a href="https://example.test/page"' in out
        assert out.endswith("</a>.")

    def test_a_bracket_the_address_opened_is_kept(self):
        out = str(linked("https://example.test/a_(b)"))
        assert 'href="https://example.test/a_(b)"' in out

    def test_a_closing_bracket_around_an_address_is_not_part_of_it(self):
        out = str(linked("(see https://example.test)"))
        assert 'href="https://example.test"' in out
        assert out.endswith(")")


class TestOnlyTheWebIsLinked:
    @pytest.mark.parametrize(
        "typed",
        [
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "data:text/html;base64,PHNjcmlwdD4=",
            "vbscript:msgbox(1)",
            "file:///etc/passwd",
            "ftp://example.test/file",
        ],
    )
    def test_it_stays_as_words(self, typed):
        out = str(linked(typed))
        assert "<a " not in out, f"{typed} became a link"

    def test_a_quote_inside_an_address_cannot_break_out_of_the_attribute(self):
        out = str(linked('https://example.test/"onmouseover="alert(1)'))
        assert 'onmouseover="alert(1)"' not in out
        assert "&#34;" in out

    def test_an_address_with_a_tag_after_it_is_still_escaped(self):
        out = str(linked("https://example.test<script>"))
        # The pattern stops at `<`, so the tag is text and the link is clean.
        assert "<script>" not in out
        assert "&lt;script&gt;" in out


class TestInitials:
    """What an avatar shows: docs/BOARD_DESIGN.md."""

    @pytest.mark.parametrize(
        ("name", "shown"),
        [
            ("Maria Santos", "MS"),
            ("Maria de los Santos", "MS"),
            ("maria", "M"),
            ("  Maria   Santos ", "MS"),
            ("", "?"),
            (None, "?"),
        ],
    )
    def test_the_first_and_last_words_give_the_letters(self, name, shown):
        assert initials(name) == shown
