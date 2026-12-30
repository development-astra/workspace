"""The icon helper (specification section 2: icons live in the repository)."""

from __future__ import annotations

import re

import pytest

from app.icons import ICON_DIR, IconNotFound, available_icons, render_icon


class TestRendering:
    def test_an_icon_renders_as_inline_svg(self):
        markup = str(render_icon("bell"))
        assert markup.startswith("<svg")
        assert markup.rstrip().endswith("</svg>")

    def test_the_icon_inherits_the_text_colour(self):
        """So it changes with the theme without a second file."""
        assert 'stroke="currentColor"' in str(render_icon("bell"))

    def test_an_icon_is_decorative_by_default(self):
        markup = str(render_icon("bell"))
        assert 'aria-hidden="true"' in markup
        assert 'focusable="false"' in markup

    def test_a_titled_icon_is_exposed_to_screen_readers(self):
        markup = str(render_icon("bell", title="Notifications"))
        assert 'role="img"' in markup
        assert 'aria-label="Notifications"' in markup
        assert "aria-hidden" not in markup

    def test_the_size_is_applied(self):
        markup = str(render_icon("bell", size=32))
        assert 'width="32"' in markup
        assert 'height="32"' in markup

    def test_a_class_can_be_added(self):
        assert "topbar__search-icon" in str(render_icon("search", css_class="topbar__search-icon"))

    def test_the_title_is_escaped(self):
        markup = str(render_icon("bell", title='Alice "A" <b>'))
        assert "<b>" not in markup
        assert "&lt;b&gt;" in markup


class TestMissingIcons:
    def test_an_unknown_icon_fails_loudly(self):
        with pytest.raises(IconNotFound):
            render_icon("definitely-not-an-icon")

    def test_a_path_cannot_be_smuggled_in(self):
        for name in ("../config", "..\\config", "a/b", "C:/Windows/win"):
            with pytest.raises(IconNotFound):
                render_icon(name)


class TestTheSet:
    def test_only_the_icons_in_use_are_shipped(self):
        """Section 2: Lucide SVGs, only the ones used."""
        app = ICON_DIR.parent.parent
        code = "".join(
            path.read_text(encoding="utf-8")
            for pattern in ("*.html", "*.py", "*.js")
            for path in app.rglob(pattern)
        )
        icons = available_icons()
        assert "bell" in icons
        unused = [name for name in icons if not re.search(f"['\"]{name}['\"]", code)]
        assert unused == [], "Icons nothing uses"
