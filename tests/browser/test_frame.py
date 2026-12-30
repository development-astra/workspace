"""The frame at each breakpoint (specification section 7.1).

Test 27 checks every screen at 375, 768 and 1440 px in step 10. These cover
the frame itself, which step 2 delivers.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

PHONE = {"width": 375, "height": 812}
TABLET = {"width": 768, "height": 1024}
DESKTOP = {"width": 1440, "height": 900}


def horizontal_overflow(page) -> bool:
    return page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"
    )


@pytest.mark.parametrize(
    ("name", "viewport"), [("phone", PHONE), ("tablet", TABLET), ("desktop", DESKTOP)]
)
class TestNoSidewaysScroll:
    """Section 7.8 and test 27: no sideways page scroll at any width."""

    def test_the_page_does_not_scroll_sideways(self, page_at, name, viewport):
        page = page_at("/", viewport=viewport)
        assert not horizontal_overflow(page), f"The page scrolls sideways at {name}"

    def test_the_page_does_not_scroll_sideways_in_night_mode(self, page_at, name, viewport):
        page = page_at("/", viewport=viewport, theme_cookie="dark")
        assert not horizontal_overflow(page)


class TestDesktop:
    def test_the_sidebar_is_248px(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        width = page.evaluate("document.querySelector('.sidebar').getBoundingClientRect().width")
        assert width == pytest.approx(248, abs=1)

    def test_the_sidebar_shows_its_labels(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        assert page.locator(".sidebar__item.is-active .sidebar__label").is_visible()

    def test_every_section_in_7_1_is_present(self, page_at):
        """The order is docs/LAYOUT_PROMPT.md's, which replaces section 7.1's.

        "Tasks" is what the list in 7.1 calls "Boards". Settings is a group
        below the divider, and Help sits under it.
        """
        page = page_at("/", viewport=DESKTOP)
        main = page.locator(".sidebar__nav > .sidebar__list").first
        labels = main.locator(".sidebar__label").all_text_contents()
        assert [text.strip() for text in labels] == [
            "Dashboard",
            "Notifications",
            "Handovers",
            "Tasks",
        ]
        group = page.locator(".sidebar__group")
        assert group.locator("> summary .sidebar__label").inner_text().strip() == "Settings"
        assert "Help" in page.locator(".sidebar__nav > .sidebar__list").last.inner_text()

    def test_the_settings_group_holds_the_settings_screens(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        group = page.locator(".sidebar__group")
        group.locator("summary").click()
        children = group.locator(".sidebar__item--child .sidebar__label").all_text_contents()
        # "People" is admin-only, so a member sees only their own settings.
        assert [text.strip() for text in children][:1] == ["User settings"]

    def test_the_bottom_bar_is_hidden(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        assert not page.locator(".bottombar").is_visible()


class TestUnder900:
    """Section 7.1: the sidebar collapses to icons."""

    def test_the_sidebar_narrows(self, page_at):
        page = page_at("/", viewport=TABLET)
        width = page.evaluate("document.querySelector('.sidebar').getBoundingClientRect().width")
        assert width == pytest.approx(72, abs=1)

    def test_the_labels_are_hidden_but_the_icons_remain(self, page_at):
        page = page_at("/", viewport=TABLET)
        assert not page.locator(".sidebar .sidebar__label").first.is_visible()
        assert page.locator(".sidebar__item").first.is_visible()

    def test_the_links_keep_their_accessible_names(self, page_at):
        """Collapsing to icons must not strip the names (section 8.6)."""
        page = page_at("/", viewport=TABLET)
        name = page.locator(".sidebar__item").first.evaluate("el => el.textContent.trim()")
        assert name == "Dashboard"


class TestUnder640:
    """Section 7.1: a bottom bar with four items and More."""

    def test_the_sidebar_is_replaced_by_the_bottom_bar(self, page_at):
        page = page_at("/", viewport=PHONE)
        assert not page.locator(".sidebar").is_visible()
        assert page.locator(".bottombar").is_visible()

    def test_the_bottom_bar_has_four_items_and_more(self, page_at):
        page = page_at("/", viewport=PHONE)
        items = page.locator(".bottombar__item")
        assert items.count() == 5
        texts = [items.nth(i).inner_text().strip() for i in range(5)]
        assert texts == ["Dashboard", "Notifications", "Handovers", "Tasks", "More"]

    def test_the_content_clears_the_bottom_bar(self, page_at):
        page = page_at("/", viewport=PHONE)
        overlap = page.evaluate(
            """
            () => {
              const content = document.querySelector('.frame__content');
              const bar = document.querySelector('.bottombar');
              const style = getComputedStyle(content);
              return parseFloat(style.paddingBottom) >= bar.getBoundingClientRect().height;
            }
            """
        )
        assert overlap, "Content can slide under the bottom bar"


class TestKeyboardAndFocus:
    """Section 8.6: everything works by keyboard and focus is always visible."""

    def test_the_first_tab_stop_is_the_skip_link(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.className") == "skip-link"

    def test_the_skip_link_becomes_visible_when_focused(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        page.keyboard.press("Tab")
        assert page.locator(".skip-link").is_visible()

    def test_the_skip_link_moves_focus_to_the_content(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_timeout(100)
        assert page.evaluate("document.activeElement.id") == "main"

    def test_focus_is_visible_on_the_navigation(self, page_at):
        page = page_at("/", viewport=DESKTOP)
        page.locator(".sidebar__item").first.focus()
        outline = page.evaluate(
            """
            () => {
              const style = getComputedStyle(document.activeElement);
              return { width: style.outlineWidth, style: style.outlineStyle };
            }
            """
        )
        assert outline["style"] != "none"
        assert float(outline["width"].replace("px", "")) >= 2

    def test_the_theme_control_is_reachable_by_keyboard(self, page_at):
        page = page_at("/", viewport=DESKTOP, theme_cookie="light")
        page.locator('[data-theme-option="dark"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.documentElement.dataset.theme === 'dark'", timeout=2000
        )
        assert page.get_attribute("html", "data-theme") == "dark"


class TestTouchTargets:
    """Section 8.6: controls are at least 44px on touch screens."""

    def test_navigation_items_are_large_enough(self, page_at):
        page = page_at("/", viewport=PHONE)
        heights = page.evaluate(
            """
            () => [...document.querySelectorAll('.bottombar__item')]
                    .map((el) => el.getBoundingClientRect().height)
            """
        )
        assert all(height >= 44 for height in heights), heights

    def test_the_live_region_is_present_and_polite(self, page_at):
        """Section 8.6: updates are announced through a polite live region."""
        page = page_at("/", viewport=DESKTOP)
        region = page.locator("#live-region")
        assert region.get_attribute("aria-live") == "polite"
        assert region.get_attribute("role") == "status"
