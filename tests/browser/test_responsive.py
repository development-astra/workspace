"""Test 27: every screen at 375, 768 and 1440 px, with no sideways scroll.

A page that scrolls sideways on a phone hides the right-hand end of every
line on it, so this walks the screens of section 7 at the three widths the
specification names and checks the document itself never grows wider than
the window. The frame's own breakpoints are covered by `test_frame.py`;
these are the screens inside it, with real content in them, because an
empty screen cannot overflow.
"""

from __future__ import annotations

import re

import pytest

pytestmark = pytest.mark.browser

PHONE = {"width": 375, "height": 812}
TABLET = {"width": 768, "height": 1024}
DESKTOP = {"width": 1440, "height": 900}

WIDTHS = [("375", PHONE), ("768", TABLET), ("1440", DESKTOP)]


def overflows(page) -> bool:
    """True when the document is wider than the window it is in.

    One pixel of slack, because a sub-pixel layout rounds up and a browser
    reports 1439.6 as 1440.
    """
    return page.evaluate(
        "document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"
    )


def widest_thing(page) -> str:
    """What is sticking out, for a failure that says where to look."""
    return page.evaluate(
        """() => {
          const limit = document.documentElement.clientWidth + 1;
          for (const el of document.querySelectorAll('body *')) {
            const box = el.getBoundingClientRect();
            if (box.right > limit || box.left < -1) {
              return `${el.tagName.toLowerCase()}.${el.className} ` +
                     `(${Math.round(box.left)} to ${Math.round(box.right)})`;
            }
          }
          return 'nothing found, so it is the page itself';
        }"""
    )


def check(page, where: str, width: str) -> None:
    assert not overflows(page), f"{where} scrolls sideways at {width}px: {widest_thing(page)}"


@pytest.fixture(scope="module")
def world(module_browser_people, live_server, browser):
    """One board with everything on it, built once for the whole module.

    Building it through the real screens for every width and every page
    would take minutes; the screens are what is being measured, not the
    making of the data.
    """
    context = browser.new_context(viewport=DESKTOP, base_url=live_server)
    admin = module_browser_people["admin"]
    context.request.post(
        f"{live_server}/login",
        form={"email": admin["email"], "password": admin["password"]},
        max_redirects=0,
    )
    page = context.new_page()

    page.goto("/boards/new")
    page.fill("#name", f"Widths for {module_browser_people['member']['name']}")
    page.fill("#description", "A board with enough on it to overflow if anything is going to.")
    page.get_by_role("button", name="Create board").click()
    page.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", page.url).group(1)

    titles = [
        "Chase the Harbour Lane invoice before the end of the month",
        "Restock the front counter",
        "Averyveryverylongunbrokenwordthatcannotwrapanywhereatall",
    ]
    task_ids = []
    for title in titles:
        page.goto(f"/tasks/new?board={board_id}")
        page.fill("#title", title)
        page.fill(
            "#description",
            "A description long enough to wrap several times over on a narrow "
            "screen, with https://example.test/a/very/long/link/that/cannot/break "
            "in the middle of it.",
        )
        page.get_by_label(module_browser_people["member"]["name"]).check()
        page.get_by_label(module_browser_people["member_two"]["name"]).check()
        page.get_by_role("button", name="Create task").click()
        page.wait_for_url(re.compile(r"/tasks/\d+$"))
        task_ids.append(re.search(r"/tasks/(\d+)", page.url).group(1))

    context.close()
    return {"board_id": board_id, "task_id": task_ids[0], "long_task_id": task_ids[2]}


@pytest.fixture()
def at(live_server, browser, module_browser_people):
    """Open a page at a width, signed in, without rebuilding the world."""
    contexts = []

    def _open(path, viewport, *, sign_in_as="member", theme_cookie=None):
        person = module_browser_people[sign_in_as]
        context = browser.new_context(viewport=viewport, base_url=live_server)
        contexts.append(context)
        context.request.post(
            f"{live_server}/login",
            form={"email": person["email"], "password": person["password"]},
            max_redirects=0,
        )
        if theme_cookie:
            context.add_cookies(
                [{"name": "astra_theme", "value": theme_cookie, "url": live_server}]
            )
        page = context.new_page()
        page.goto(path, wait_until="networkidle")
        return page

    yield _open

    for context in contexts:
        context.close()


@pytest.mark.parametrize(("width", "viewport"), WIDTHS)
class TestEveryScreen:
    """Section 7's screens, at each of test 27's three widths."""

    def test_the_dashboard(self, at, world, width, viewport):
        check(at("/", viewport), "The dashboard", width)

    def test_the_admin_dashboard(self, at, world, width, viewport):
        check(at("/", viewport, sign_in_as="admin"), "The admin dashboard", width)

    def test_the_board_list(self, at, world, width, viewport):
        check(at("/boards", viewport), "The list of boards", width)

    def test_the_board(self, at, world, width, viewport):
        check(at(f"/boards/{world['board_id']}", viewport), "The board", width)

    def test_the_board_as_a_list(self, at, world, width, viewport):
        page = at(f"/boards/{world['board_id']}?view=list", viewport)
        check(page, "The List view", width)

    def test_the_board_as_a_grid(self, at, world, width, viewport):
        page = at(f"/boards/{world['board_id']}?view=grid", viewport)
        check(page, "The Grid view", width)

    def test_a_task(self, at, world, width, viewport):
        check(at(f"/tasks/{world['task_id']}", viewport), "A task", width)

    def test_a_task_with_an_unbreakable_title(self, at, world, width, viewport):
        page = at(f"/tasks/{world['long_task_id']}", viewport)
        check(page, "A task with a very long word in its title", width)

    def test_the_handover_feed(self, at, world, width, viewport):
        check(at("/handovers", viewport), "The handover feed", width)

    def test_search_results(self, at, world, width, viewport):
        check(at("/search?q=invoice", viewport), "Search results", width)

    def test_the_notifications_screen(self, at, world, width, viewport):
        check(at("/notifications", viewport), "Notifications", width)

    def test_the_help_page(self, at, world, width, viewport):
        check(at("/help", viewport), "Help", width)

    def test_the_profile_settings(self, at, world, width, viewport):
        check(at("/settings/profile", viewport), "Settings", width)

    def test_the_people_screen(self, at, world, width, viewport):
        page = at("/settings/people/", viewport, sign_in_as="admin")
        check(page, "People", width)

    def test_the_person_form(self, at, world, width, viewport):
        page = at("/settings/people/new", viewport, sign_in_as="admin")
        page.get_by_role("button", name="Add shifts").click()
        check(page, "The person form", width)

    def test_the_labels_screen(self, at, world, width, viewport):
        page = at("/settings/labels", viewport, sign_in_as="admin")
        check(page, "Labels", width)

    def test_the_task_form(self, at, world, width, viewport):
        page = at(f"/tasks/new?board={world['board_id']}", viewport, sign_in_as="admin")
        check(page, "The task form", width)

    def test_the_logout_page(self, at, world, width, viewport):
        check(at("/logout", viewport), "The logout page", width)

    def test_an_error_page(self, at, world, width, viewport):
        check(at("/boards/999999", viewport), "The error page", width)

    def test_the_login_page(self, live_server, browser, width, viewport):
        context = browser.new_context(viewport=viewport, base_url=live_server)
        page = context.new_page()
        page.goto("/login", wait_until="networkidle")
        check(page, "The login page", width)
        context.close()


@pytest.mark.parametrize(("width", "viewport"), WIDTHS)
class TestTheSameAtNight:
    """Night mode changes colours, not widths, but a border can change both."""

    def test_the_board_at_night(self, at, world, width, viewport):
        page = at(f"/boards/{world['board_id']}", viewport, theme_cookie="dark")
        check(page, "The board at night", width)

    def test_a_task_at_night(self, at, world, width, viewport):
        page = at(f"/tasks/{world['task_id']}", viewport, theme_cookie="dark")
        check(page, "A task at night", width)


class TestThePanel:
    """The task panel is a dialog, so it can overflow where the page does not."""

    @pytest.mark.parametrize(("width", "viewport"), WIDTHS)
    def test_the_panel_stays_inside_the_window(self, at, world, width, viewport):
        page = at(f"/boards/{world['board_id']}", viewport)
        page.locator(f'[data-open-task="{world["task_id"]}"]').first.click()
        page.wait_for_selector("[data-task-panel][open]")
        page.wait_for_timeout(300)
        box = page.locator("[data-task-panel]").bounding_box()
        assert box["x"] >= -1, f"The panel starts off-screen at {width}px"
        assert box["x"] + box["width"] <= viewport["width"] + 1, (
            f"The panel is wider than the window at {width}px"
        )
        check(page, "The board with the panel open", width)


def test_the_board_holds_the_hidden_words_on_its_cards(at, world):
    """One that escapes widens a phone's page, and a task opens off-centre."""
    page = at(f"/boards/{world['board_id']}", PHONE)
    outside = page.evaluate(
        """() => {
          const board = document.querySelector('.columns');
          return [...board.querySelectorAll('.visually-hidden')]
            .filter((el) => el.offsetParent && !board.contains(el.offsetParent)).length;
        }"""
    )
    assert outside == 0
