"""Test 26: Day, Night and Auto, including no flash on load and the correct logo.

Specification section 14, test 26; behaviour from section 8.5.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

DAY_BG = "rgb(246, 246, 243)"  # --bg  #F6F6F3
NIGHT_BG = "rgb(7, 10, 31)"  # --bg  #070A1F


def background_of(page) -> str:
    return page.evaluate("getComputedStyle(document.body).backgroundColor")


def logo_src(page) -> str:
    return page.get_attribute("[data-logo]", "src")


class TestThreeModes:
    def test_day_mode_uses_the_light_palette(self, page_at):
        page = page_at("/", theme_cookie="light", color_scheme="dark")
        assert page.get_attribute("html", "data-theme") == "light"
        assert background_of(page) == DAY_BG

    def test_night_mode_uses_the_dark_palette(self, page_at):
        page = page_at("/", theme_cookie="dark", color_scheme="light")
        assert page.get_attribute("html", "data-theme") == "dark"
        assert background_of(page) == NIGHT_BG

    def test_auto_follows_a_light_device(self, page_at):
        page = page_at("/", theme_cookie="auto", color_scheme="light")
        assert page.get_attribute("html", "data-theme") == "light"
        assert background_of(page) == DAY_BG

    def test_auto_follows_a_dark_device(self, page_at):
        page = page_at("/", theme_cookie="auto", color_scheme="dark")
        assert page.get_attribute("html", "data-theme") == "dark"
        assert background_of(page) == NIGHT_BG

    def test_auto_is_the_default_with_no_cookie(self, page_at):
        page = page_at("/", color_scheme="dark")
        assert page.get_attribute("html", "data-theme-choice") == "auto"
        assert page.get_attribute("html", "data-theme") == "dark"


class TestAutoChangesWithTheDevice:
    """Section 8.5: auto changes with the device setting, without a reload."""

    def test_the_page_follows_the_device_without_reloading(self, page_at):
        page = page_at("/", theme_cookie="auto", color_scheme="light")
        assert background_of(page) == DAY_BG

        page.emulate_media(color_scheme="dark")
        page.wait_for_function(
            "() => document.documentElement.dataset.theme === 'dark'", timeout=2000
        )
        assert background_of(page) == NIGHT_BG
        assert logo_src(page).endswith("astra-logo-night.png")

    def test_a_fixed_choice_ignores_the_device(self, page_at):
        page = page_at("/", theme_cookie="light", color_scheme="light")
        page.emulate_media(color_scheme="dark")
        page.wait_for_timeout(200)
        assert page.get_attribute("html", "data-theme") == "light"


class TestNoFlashOnLoad:
    """Section 8.5: the theme is set before the first paint."""

    def test_the_document_starts_dark_in_night_mode(self, page_at, live_server, browser):
        """The attribute must be right before any stylesheet or body exists."""
        context = browser.new_context(color_scheme="dark", base_url=live_server)
        context.add_cookies([{"name": "astra_theme", "value": "dark", "url": live_server}])
        page = context.new_page()

        seen = []
        # Runs in every frame before the page's own scripts: if the theme were
        # applied late, nothing would be set at this point.
        page.add_init_script(
            """
            document.addEventListener('readystatechange', () => {
              if (document.readyState === 'interactive') {
                window.__themeAtParse = document.documentElement.dataset.theme || null;
              }
            });
            """
        )
        page.goto("/", wait_until="domcontentloaded")
        seen.append(page.evaluate("window.__themeAtParse"))
        context.close()

        assert seen == ["dark"], (
            "The theme was not applied while the document was still parsing, "
            "so the first paint would flash the wrong theme."
        )

    def test_the_head_script_runs_before_the_stylesheets(self, page_at):
        page = page_at("/", theme_cookie="dark")
        order = page.evaluate(
            """
            () => {
              const nodes = [...document.head.children];
              const script = nodes.findIndex(
                (n) => n.tagName === 'SCRIPT' && !n.src
              );
              const style = nodes.findIndex(
                (n) => n.tagName === 'LINK' && n.rel === 'stylesheet'
              );
              return { script, style };
            }
            """
        )
        assert order["script"] != -1 and order["style"] != -1
        assert order["script"] < order["style"]

    def test_color_scheme_matches_the_theme(self, page_at):
        """Stops the browser painting white scrollbars and form controls."""
        night = page_at("/", theme_cookie="dark")
        assert "dark" in night.evaluate("getComputedStyle(document.documentElement).colorScheme")
        day = page_at("/", theme_cookie="light")
        assert "light" in day.evaluate("getComputedStyle(document.documentElement).colorScheme")


class TestTheLogo:
    """Section 8.1: white lettering on dark surfaces, navy on light ones."""

    def test_night_mode_serves_the_night_logo(self, page_at):
        page = page_at("/", theme_cookie="dark")
        assert logo_src(page).endswith("astra-logo-night.png")

    def test_day_mode_serves_the_day_logo(self, page_at):
        page = page_at("/", theme_cookie="light")
        assert logo_src(page).endswith("astra-logo-day.png")

    def test_the_logo_is_served_and_is_a_png(self, page_at, live_server):
        page = page_at("/", theme_cookie="light")
        response = page.request.get(f"{live_server}/static/brand/astra-logo-day.png")
        assert response.status == 200
        assert response.headers["content-type"] == "image/png"

    def test_the_logo_is_not_shown_wider_than_107px(self, page_at):
        """Section 8.1, until larger artwork replaces the 213x87 PNGs."""
        page = page_at("/", theme_cookie="light")
        width = page.evaluate("document.querySelector('[data-logo]').getBoundingClientRect().width")
        assert width <= 107.5, f"The logo is {width}px wide"

    def test_the_logo_keeps_its_aspect_ratio(self, page_at):
        """Section 8.1: do not stretch the mark."""
        page = page_at("/", theme_cookie="light")
        box = page.evaluate(
            """
            () => {
              const el = document.querySelector('[data-logo]');
              const r = el.getBoundingClientRect();
              return { width: r.width, height: r.height,
                       natural: el.naturalWidth / el.naturalHeight };
            }
            """
        )
        assert box["width"] / box["height"] == pytest.approx(box["natural"], rel=0.02)

    def test_the_logo_has_a_text_alternative(self, page_at):
        page = page_at("/", theme_cookie="light")
        assert page.get_attribute("[data-logo]", "alt") == "Astra Tasks"


class TestTheThemeControl:
    def test_all_three_options_are_offered(self, page_at):
        page = page_at("/")
        options = page.locator("[data-theme-option]")
        assert options.count() == 3
        assert [options.nth(i).get_attribute("data-theme-option") for i in range(3)] == [
            "light",
            "dark",
            "auto",
        ]

    def test_choosing_night_switches_the_page(self, page_at):
        page = page_at("/", theme_cookie="light")
        page.click("[data-theme-menu] summary")
        page.click('[data-theme-option="dark"]')
        page.wait_for_function(
            "() => document.documentElement.dataset.theme === 'dark'", timeout=2000
        )
        assert background_of(page) == NIGHT_BG
        assert logo_src(page).endswith("astra-logo-night.png")

    def test_the_choice_survives_a_reload(self, page_at):
        """Section 8.5: saved in a cookie, so the login page matches too."""
        page = page_at("/", theme_cookie="light")
        page.click("[data-theme-menu] summary")
        page.click('[data-theme-option="dark"]')
        page.wait_for_function(
            "() => document.documentElement.dataset.theme === 'dark'", timeout=2000
        )
        page.reload(wait_until="domcontentloaded")
        assert page.get_attribute("html", "data-theme") == "dark"

    def test_the_selected_option_is_announced_not_only_coloured(self, page_at):
        """Section 8.6: status is never shown by colour alone."""
        page = page_at("/", theme_cookie="dark")
        selected = page.locator('[data-theme-option="dark"]')
        assert selected.get_attribute("aria-checked") == "true"
        assert page.locator('[data-theme-option="light"]').get_attribute("aria-checked") == "false"

    def test_the_control_is_a_radio_group(self, page_at):
        page = page_at("/")
        assert page.locator('[role="radiogroup"]').count() == 1
        assert page.locator('[role="radio"]').count() == 3
