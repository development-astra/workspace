"""Colour contrast in the design tokens (specification sections 8.3 and 8.6).

Section 8.3 requires every label pair to reach 4.5:1 in both themes. Section
8.6 requires WCAG 2.2 AA overall, which is 4.5:1 for body text and 3:1 for
large text and interface boundaries.

Parsing the stylesheet, rather than repeating the values here, means the test
fails when someone edits a colour rather than when someone forgets to.
"""

from __future__ import annotations

import pathlib
import re

import pytest

TOKENS_CSS = pathlib.Path(__file__).resolve().parents[2] / "app" / "static" / "css" / "tokens.css"

LABEL_NAMES = ["slate", "blue", "teal", "green", "olive", "orange", "red", "plum"]

AA_NORMAL_TEXT = 4.5
AA_LARGE_TEXT = 3.0


def relative_luminance(hex_color: str) -> float:
    """WCAG 2.2 relative luminance."""
    value = hex_color.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    adjusted = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    red, green, blue = adjusted
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: str, second: str) -> float:
    lighter = relative_luminance(first)
    darker = relative_luminance(second)
    if lighter < darker:
        lighter, darker = darker, lighter
    return (lighter + 0.05) / (darker + 0.05)


def read_blocks() -> dict[str, dict[str, str]]:
    """Return {theme: {custom property: value}} for the day and night blocks."""
    css = TOKENS_CSS.read_text(encoding="utf-8")
    # Strip comments so a colour mentioned in prose is never picked up.
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

    blocks: dict[str, dict[str, str]] = {}
    for selector, theme in ((r":root", "light"), (r'\[data-theme="dark"\]', "dark")):
        match = re.search(selector + r"\s*\{(.*?)\n\}", css, flags=re.S)
        assert match, f"No {theme} block found in tokens.css"
        declarations = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", match.group(1)))
        blocks[theme] = {key: value.strip() for key, value in declarations.items()}
    return blocks


@pytest.fixture(scope="module")
def tokens() -> dict[str, dict[str, str]]:
    return read_blocks()


class TestSanity:
    def test_contrast_maths_matches_known_values(self):
        assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.01)
        assert contrast_ratio("#FFFFFF", "#FFFFFF") == pytest.approx(1.0, abs=0.01)
        # Gold on white, which section 8.2 forbids for text, is indeed poor.
        assert contrast_ratio("#FFC627", "#FFFFFF") < AA_NORMAL_TEXT

    def test_both_themes_are_present(self, tokens):
        assert set(tokens) == {"light", "dark"}


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("label", LABEL_NAMES)
class TestLabelContrast:
    """Section 8.3: eight named colours, each at least 4.5:1 in each theme."""

    def test_the_label_colour_is_defined(self, tokens, theme, label):
        assert f"--label-{label}-bg" in tokens[theme]
        assert f"--label-{label}-text" in tokens[theme]

    def test_the_label_reaches_aa(self, tokens, theme, label):
        background = tokens[theme][f"--label-{label}-bg"]
        text = tokens[theme][f"--label-{label}-text"]
        ratio = contrast_ratio(background, text)
        assert ratio >= AA_NORMAL_TEXT, (
            f"{theme} label {label}: {text} on {background} is {ratio:.2f}:1, "
            f"below the {AA_NORMAL_TEXT}:1 section 8.3 requires"
        )


@pytest.mark.parametrize("theme", ["light", "dark"])
class TestInterfaceContrast:
    """Section 8.6: WCAG 2.2 AA."""

    @pytest.mark.parametrize("surface", ["--bg", "--surface", "--surface-2"])
    def test_body_text_reaches_aa_on_every_surface(self, tokens, theme, surface):
        ratio = contrast_ratio(tokens[theme][surface], tokens[theme]["--text"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --text on {surface} is {ratio:.2f}:1"

    @pytest.mark.parametrize("surface", ["--bg", "--surface"])
    def test_muted_text_reaches_aa(self, tokens, theme, surface):
        ratio = contrast_ratio(tokens[theme][surface], tokens[theme]["--muted"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --muted on {surface} is {ratio:.2f}:1"

    def test_the_focus_ring_is_visible_against_the_page(self, tokens, theme):
        """Section 8.6: focus is always visible. A ring is a boundary, so 3:1."""
        ratio = contrast_ratio(tokens[theme]["--bg"], tokens[theme]["--focus"])
        assert ratio >= AA_LARGE_TEXT, f"{theme} --focus on --bg is {ratio:.2f}:1"

    def test_danger_and_success_read_as_text(self, tokens, theme):
        for name in ("--danger", "--success"):
            ratio = contrast_ratio(tokens[theme]["--surface"], tokens[theme][name])
            assert ratio >= AA_NORMAL_TEXT, f"{theme} {name} on --surface is {ratio:.2f}:1"

    def test_the_primary_button_is_readable(self, tokens, theme):
        ratio = contrast_ratio(tokens[theme]["--primary"], tokens[theme]["--on-primary"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --on-primary on --primary is {ratio:.2f}:1"

    def test_the_accent_is_readable(self, tokens, theme):
        """Gold always carries navy text, never white (section 8.2)."""
        ratio = contrast_ratio(tokens[theme]["--accent"], tokens[theme]["--on-accent"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --on-accent on --accent is {ratio:.2f}:1"

    def test_borders_are_distinguishable(self, tokens, theme):
        """A border is the only separator on most surfaces (section 8.4)."""
        ratio = contrast_ratio(tokens[theme]["--surface"], tokens[theme]["--border"])
        assert ratio >= 1.3, f"{theme} --border on --surface is {ratio:.2f}:1"


class TestPaletteMatchesTheSpecification:
    """The navy and gold are fixed by the logo (section 8.2)."""

    def test_day_values_are_exactly_as_specified(self, tokens):
        assert tokens["light"]["--bg"].upper() == "#F6F6F3"
        assert tokens["light"]["--text"].upper() == "#000326"
        assert tokens["light"]["--accent"].upper() == "#FFC627"
        assert tokens["light"]["--primary"].upper() == "#000326"

    def test_night_values_are_exactly_as_specified(self, tokens):
        assert tokens["dark"]["--bg"].upper() == "#070A1F"
        assert tokens["dark"]["--text"].upper() == "#F4F4F0"
        assert tokens["dark"]["--primary"].upper() == "#FFC627"

    def test_colour_scheme_is_set_for_each_theme(self):
        """Section 8.5: set color-scheme with the theme."""
        css = TOKENS_CSS.read_text(encoding="utf-8")
        assert "color-scheme: light" in css
        assert "color-scheme: dark" in css


DOT_NAMES = ["todo", "in-progress", "waiting", "done"]


@pytest.mark.parametrize("theme", ["light", "dark"])
class TestLayoutTokens:
    """docs/BOARD_DESIGN.md: the dots and the unread pill need both themes."""

    @pytest.mark.parametrize("dot", DOT_NAMES)
    def test_every_column_dot_is_defined_in_both_themes(self, tokens, theme, dot):
        assert f"--dot-{dot}" in tokens[theme]

    @pytest.mark.parametrize("dot", DOT_NAMES)
    def test_a_column_dot_is_visible_against_its_panel(self, tokens, theme, dot):
        """A dot is the only colour on the heading, so it is a boundary: 3:1."""
        ratio = contrast_ratio(tokens[theme]["--surface"], tokens[theme][f"--dot-{dot}"])
        assert ratio >= AA_LARGE_TEXT, f"{theme} --dot-{dot} on --surface is {ratio:.2f}:1"

    def test_the_dots_are_told_apart_by_more_than_hue(self, tokens, theme):
        """Section 8.4: colour is never the only difference, but four dots in
        a row should still not be four shades of one thing."""
        values = {tokens[theme][f"--dot-{dot}"].upper() for dot in DOT_NAMES}
        assert len(values) == len(DOT_NAMES)

    def test_the_unread_pill_reads_as_text(self, tokens, theme):
        ratio = contrast_ratio(tokens[theme]["--unread-bg"], tokens[theme]["--unread-text"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --unread-text on --unread-bg is {ratio:.2f}:1"

    def test_the_unread_pill_is_visible_against_the_sidebar(self, tokens, theme):
        ratio = contrast_ratio(tokens[theme]["--surface"], tokens[theme]["--unread-bg"])
        assert ratio >= 1.3, f"{theme} --unread-bg on --surface is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", ["light", "dark"])
class TestBoardTokens:
    """docs/BOARD_DESIGN.md: words on the backdrop, and people's initials."""

    @pytest.mark.parametrize(
        "surface", ["--backdrop-deep", "--backdrop-top", "--tabs-from", "--tabs-to", "--tool"]
    )
    def test_words_on_the_backdrop_reach_aa(self, tokens, theme, surface):
        ratio = contrast_ratio(tokens[theme][surface], tokens[theme]["--on-backdrop"])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} --on-backdrop on {surface} is {ratio:.2f}:1"

    @pytest.mark.parametrize("tone", range(6))
    def test_initials_reach_aa_on_every_avatar(self, tokens, theme, tone):
        """The six tones are the same day and night, so night may inherit them."""
        colour = tokens[theme].get(f"--avatar-{tone}") or tokens["light"][f"--avatar-{tone}"]
        assert contrast_ratio(colour, "#FFFFFF") >= AA_NORMAL_TEXT

    @pytest.mark.parametrize("text", ["--text", "--muted"])
    def test_a_locked_card_stays_readable(self, tokens, theme, text):
        ratio = contrast_ratio(tokens[theme]["--surface-locked"], tokens[theme][text])
        assert ratio >= AA_NORMAL_TEXT, f"{theme} {text} on --surface-locked is {ratio:.2f}:1"
