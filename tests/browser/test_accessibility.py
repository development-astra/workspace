"""Section 8.6: WCAG 2.2 AA on the screens themselves.

The frame's own keyboard behaviour — the skip link, the navigation, the
theme control and the live region — is covered by `test_frame.py`. These
are the things a screen can get wrong on its own: a heading out of order,
a control with no name, a touch target too small to hit, a dialog that
loses somebody's place, and motion that keeps moving when the person has
asked it not to.

Colour contrast is arithmetic, not behaviour, so it is checked once over
the tokens themselves in `tests/unit/test_design_tokens.py`.
"""

from __future__ import annotations

import itertools
import re

import pytest

pytestmark = pytest.mark.browser

PHONE = {"width": 375, "height": 812}
DESKTOP = {"width": 1440, "height": 900}

#: Every screen in section 7 that needs no board of its own.
PLAIN_SCREENS = [
    ("the dashboard", "/", "member"),
    ("the admin dashboard", "/", "admin"),
    ("the list of boards", "/boards", "member"),
    ("the handover feed", "/handovers", "member"),
    ("search", "/search?q=a", "member"),
    ("notifications", "/notifications", "member"),
    ("help", "/help", "member"),
    ("settings", "/settings/profile", "member"),
    ("people", "/settings/people/", "admin"),
    ("adding a person", "/settings/people/new", "admin"),
    ("labels", "/settings/labels", "admin"),
    ("the logout page", "/logout", "member"),
]


@pytest.fixture(scope="module")
def world(module_browser_people, live_server, browser):
    """A board with a task on it, built once for the module."""
    context = browser.new_context(viewport=DESKTOP, base_url=live_server)
    admin = module_browser_people["admin"]
    context.request.post(
        f"{live_server}/login",
        form={"email": admin["email"], "password": admin["password"]},
        max_redirects=0,
    )
    page = context.new_page()

    page.goto("/boards/new")
    page.fill("#name", f"Access for {module_browser_people['member']['name']}")
    page.get_by_role("button", name="Create board").click()
    page.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", page.url).group(1)

    page.goto(f"/tasks/new?board={board_id}")
    page.fill("#title", "Chase the Harbour Lane invoice")
    page.fill("#description", "The October invoice has not arrived.")
    page.get_by_label(module_browser_people["member"]["name"]).check()
    page.get_by_label(module_browser_people["member_two"]["name"]).check()
    page.get_by_role("button", name="Create task").click()
    page.wait_for_url(re.compile(r"/tasks/\d+$"))
    task_id = re.search(r"/tasks/(\d+)", page.url).group(1)

    context.close()
    return {"board_id": board_id, "task_id": task_id}


@pytest.fixture()
def at(live_server, browser, module_browser_people):
    contexts = []

    def _open(path, *, viewport=None, sign_in_as="member", reduced_motion=None, touch=False):
        person = module_browser_people[sign_in_as]
        context = browser.new_context(
            viewport=viewport or DESKTOP,
            base_url=live_server,
            reduced_motion=reduced_motion,
            has_touch=touch,
        )
        contexts.append(context)
        context.request.post(
            f"{live_server}/login",
            form={"email": person["email"], "password": person["password"]},
            max_redirects=0,
        )
        page = context.new_page()
        page.goto(path, wait_until="networkidle")
        return page

    yield _open

    for context in contexts:
        context.close()


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "path", "who"), PLAIN_SCREENS)
class TestEveryScreenIsStructured:
    def test_it_has_exactly_one_first_level_heading(self, at, world, name, path, who):
        page = at(path, sign_in_as=who)
        headings = page.locator("h1").all_inner_texts()
        assert len(headings) == 1, f"{name} has {len(headings)} h1 elements: {headings}"
        assert headings[0].strip(), f"{name} has an empty h1"

    def test_its_heading_levels_do_not_skip(self, at, world, name, path, who):
        page = at(path, sign_in_as=who)
        levels = page.evaluate(
            "() => [...document.querySelectorAll('main h1,main h2,main h3,main h4')]"
            ".map(h => Number(h.tagName[1]))"
        )
        for before, after in itertools.pairwise(levels):
            assert after <= before + 1, f"{name} jumps from h{before} to h{after}"

    def test_it_has_one_main_landmark(self, at, world, name, path, who):
        page = at(path, sign_in_as=who)
        assert page.locator("main").count() == 1, f"{name} does not have exactly one main"

    def test_every_control_has_a_name(self, at, world, name, path, who):
        """A button or a field with no name is a button nobody can describe."""
        page = at(path, sign_in_as=who)
        nameless = page.evaluate(
            """() => {
              const named = (el) => {
                if (el.getAttribute('aria-label')?.trim()) return true;
                const by = el.getAttribute('aria-labelledby');
                if (by && by.split(/\\s+/).some(id => document.getElementById(id))) return true;
                if (el.labels && el.labels.length) return true;
                if (el.title?.trim()) return true;
                // An icon-only control is named by the picture inside it.
                if ([...el.querySelectorAll('img[alt], [role=img][aria-label]')]
                      .some(inner => (inner.alt || inner.getAttribute('aria-label') || '').trim()))
                  return true;
                return (el.textContent || el.value || '').trim().length > 0;
              };
              // textContent reads a closed menu too, so a menu that has not
              // been opened yet is still checked rather than skipped.
              return [...document.querySelectorAll(
                'button, a[href], input:not([type=hidden]), select, textarea'
              )]
                .filter(el => !named(el))
                .map(el => el.outerHTML.slice(0, 120));
            }"""
        )
        assert nameless == [], f"{name} has controls with no accessible name: {nameless}"

    def test_every_icon_is_hidden_or_named(self, at, world, name, path, who):
        """An icon beside a word is read out twice unless it is hidden.

        An icon standing on its own, such as the menu button's, is the other
        way round: it is the only name that button has, so it must be a
        named image.
        """
        page = at(path, sign_in_as=who)
        wrong = page.evaluate(
            """() => [...document.querySelectorAll('svg.icon')]
                 .filter(svg => svg.getAttribute('aria-hidden') !== 'true'
                             && !(svg.getAttribute('role') === 'img'
                                  && svg.getAttribute('aria-label')?.trim()))
                 .map(svg => svg.outerHTML.slice(0, 80))"""
        )
        assert wrong == [], f"{name} has icons that are neither hidden nor named: {wrong}"

    def test_nothing_takes_itself_out_of_order(self, at, world, name, path, who):
        """A positive tabindex re-orders the page for keyboard users only."""
        page = at(path, sign_in_as=who)
        positive = page.evaluate(
            "() => [...document.querySelectorAll('[tabindex]')]"
            ".map(el => Number(el.getAttribute('tabindex'))).filter(n => n > 0)"
        )
        assert positive == [], f"{name} has a positive tabindex: {positive}"


class TestTheBoardAndTheTask:
    """The two screens that need a board behind them."""

    def test_the_board_has_one_heading_and_one_main(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        assert page.locator("h1").count() == 1
        assert page.locator("main").count() == 1

    def test_each_column_is_a_named_region(self, at, world):
        """Section 7.3: four columns, so a screen reader can jump between them."""
        page = at(f"/boards/{world['board_id']}")
        names = page.locator("section.column").evaluate_all(
            """els => els.map(el => {
                 const by = el.getAttribute('aria-labelledby');
                 return el.getAttribute('aria-label')
                     || (by && document.getElementById(by)?.innerText.trim());
               })"""
        )
        assert all(names), f"A column has no name: {names}"
        assert len(names) == 4

    def test_a_task_page_has_one_heading(self, at, world):
        page = at(f"/tasks/{world['task_id']}")
        assert page.locator("h1").count() == 1


# --------------------------------------------------------------------------
# Touch
# --------------------------------------------------------------------------


class TestTouchTargets:
    """Section 8.6: at least 44px on a touch screen.

    "On touch screens", so the browser is told it is one. A narrow window
    on a laptop is still driven with a mouse and does not need the extra
    height.
    """

    @pytest.mark.parametrize(("name", "path", "who"), PLAIN_SCREENS)
    def test_every_control_is_big_enough_on_a_phone(self, at, world, name, path, who):
        """A box or a radio is measured by the label around it, which is
        what a finger lands on; the 18px box itself is not the target."""
        page = at(path, viewport=PHONE, sign_in_as=who, touch=True)
        small = page.evaluate(
            """() => [...document.querySelectorAll(
                 'button, a[href], select, textarea,' +
                 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]),' +
                 'label.field--checkbox, label.chip-toggle'
               )]
                 .filter(el => el.checkVisibility())
                 .map(el => ({ html: el.outerHTML.slice(0, 90),
                               box: el.getBoundingClientRect() }))
                 .filter(({ box }) => box.height > 0 && box.height < 44)
                 .map(({ html, box }) => `${html} is ${Math.round(box.height)}px`)"""
        )
        assert small == [], f"{name} has controls under 44px: {small}"

    def test_the_hidden_skip_link_is_big_enough_once_it_shows(self, at, world):
        """It is the first thing a keyboard reaches, so it is a real target."""
        page = at("/", viewport=PHONE, touch=True)
        page.keyboard.press("Tab")
        height = page.locator(".skip-link").evaluate("el => el.getBoundingClientRect().height")
        assert height >= 44, height

    def test_a_checkbox_has_a_large_enough_label_to_hit(self, at, world):
        """The box itself is small; what you press is the label around it."""
        page = at("/settings/profile", viewport=PHONE, touch=True)
        heights = page.locator("label.field--checkbox").evaluate_all(
            "els => els.map(el => el.getBoundingClientRect().height)"
        )
        assert all(height >= 44 for height in heights), heights

    def test_a_mouse_keeps_the_compact_controls(self, at, world):
        """The extra height is for fingers; a pointer does not need it."""
        page = at("/", viewport=PHONE, touch=False)
        height = page.locator("[data-theme-option]").first.evaluate(
            "el => el.getBoundingClientRect().height"
        )
        assert height < 44, "The compact control grew for a mouse as well"


# --------------------------------------------------------------------------
# The dialog
# --------------------------------------------------------------------------


class TestTheTaskPanel:
    """Section 8.6: dialogs trap focus and give it back."""

    def test_it_is_a_modal_dialog(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        page.locator(f'[data-open-task="{world["task_id"]}"]').first.click()
        page.wait_for_selector("[data-task-panel][open]")
        assert page.evaluate("document.querySelector('[data-task-panel]').matches(':modal')"), (
            "The panel is open but not modal, so focus can leave it"
        )

    def test_focus_moves_into_it(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        page.locator(f'[data-open-task="{world["task_id"]}"]').first.click()
        page.wait_for_selector("[data-task-panel][open]")
        page.wait_for_timeout(300)
        assert page.evaluate(
            "document.querySelector('[data-task-panel]').contains(document.activeElement)"
        ), "Focus stayed on the board behind the panel"

    def test_focus_does_not_leave_it_by_tabbing(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        page.locator(f'[data-open-task="{world["task_id"]}"]').first.click()
        page.wait_for_selector("[data-task-panel][open]")
        page.wait_for_timeout(300)
        for _ in range(25):
            page.keyboard.press("Tab")
            # Chromium passes through the document itself once per lap round
            # a modal dialog. What matters is that nothing behind the panel
            # is ever reached.
            assert page.evaluate(
                """() => {
                  const panel = document.querySelector('[data-task-panel]');
                  const here = document.activeElement;
                  return here === document.body || panel.contains(here);
                }"""
            ), "Tab took focus out of the panel and onto the board"

    def test_escape_closes_it_and_gives_focus_back_to_the_card(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        card = page.locator(f'[data-open-task="{world["task_id"]}"]').first
        card.click()
        page.wait_for_selector("[data-task-panel][open]")
        page.wait_for_timeout(300)
        page.keyboard.press("Escape")
        # A closed dialog is not visible, so this waits on the property.
        page.wait_for_function("() => !document.querySelector('[data-task-panel]').open")
        page.wait_for_timeout(300)
        assert page.evaluate(
            """(id) => document.activeElement.closest(`[data-open-task="${id}"]`) !== null""",
            world["task_id"],
        ), "Closing the panel left focus on the page body"


# --------------------------------------------------------------------------
# Motion and colour
# --------------------------------------------------------------------------


class TestMotion:
    """Section 8.4: motion is turned off under prefers-reduced-motion."""

    def test_transitions_are_off_when_asked(self, at, world):
        page = at("/", reduced_motion="reduce")
        durations = page.evaluate(
            """() => [...document.querySelectorAll('body *')]
                 .map(el => getComputedStyle(el))
                 .flatMap(s => [s.transitionDuration, s.animationDuration])
                 .flatMap(value => value.split(',').map(part => parseFloat(part) || 0))
                 .filter(seconds => seconds > 0.01)"""
        )
        assert durations == [], f"Something still moves under reduced motion: {durations[:5]}"

    def test_motion_is_there_when_it_is_not(self, at, world):
        """The rule above would also pass if nothing ever moved."""
        page = at("/")
        durations = page.evaluate(
            """() => [...document.querySelectorAll('body *')]
                 .map(el => getComputedStyle(el).transitionDuration)
                 .filter(value => value && value !== '0s')"""
        )
        assert durations, "Nothing on the page transitions at all"


class TestStatusIsNeverColourAlone:
    """Section 8.6, and section 10's rule written out in the design."""

    def test_an_overdue_date_says_the_word(self, at, world, module_browser_people, live_server):
        page = at(f"/boards/{world['board_id']}?view=list")
        for text in page.locator(".is-overdue").all_inner_texts():
            assert "overdue" in text.lower(), f"An overdue date shows only colour: {text!r}"

    def test_the_locked_card_says_who_has_it(self, at, world):
        page = at(f"/boards/{world['board_id']}")
        for text in page.locator(".task-card__status").all_inner_texts():
            assert text.strip(), "A status badge has colour and no words"
