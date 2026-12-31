"""Loading and offline, in a real browser (specification section 7.8).

Neither state exists on the server: one is the gap before an answer
arrives and the other is what happens when none does. Both are therefore
tested where they happen, with the browser's own offline switch and with
the panel caught mid-flight.

The rule that matters most is the last clause of section 7.8: "Disable
actions, and keep any typed text."
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

HALF_WRITTEN = "The purchase order number is"


def make_board_and_task(admin, people, title: str) -> tuple[str, str]:
    admin.goto("/boards/new")
    admin.fill("#name", f"States board for {people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return board_id, admin.url.rsplit("/", 1)[1]


def test_going_offline_says_so_and_keeps_what_was_typed(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _board_id, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")
    box = member.locator("[data-comment-form] textarea")
    box.fill(HALF_WRITTEN)

    bar = member.locator("[data-offline]")
    expect(bar).to_be_hidden()

    member.context.set_offline(True)
    member.evaluate("() => window.dispatchEvent(new Event('offline'))")

    expect(bar).to_be_visible()
    # The sentence of section 7.8, set with proper apostrophes.
    expect(bar).to_contain_text("You\u2019re offline. Changes can\u2019t be saved right now.")

    # Section 7.8: the actions are off and the words are untouched.
    expect(member.get_by_role("button", name="Comment")).to_be_disabled()
    expect(member.get_by_role("button", name="Start")).to_be_disabled()
    expect(box).to_have_value(HALF_WRITTEN)

    member.context.set_offline(False)
    member.evaluate("() => window.dispatchEvent(new Event('online'))")

    expect(bar).to_be_hidden()
    expect(member.get_by_role("button", name="Comment")).to_be_enabled()
    expect(box).to_have_value(HALF_WRITTEN)


def test_what_was_typed_can_be_sent_once_the_connection_is_back(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _board_id, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")
    member.locator("[data-comment-form] textarea").fill(HALF_WRITTEN)

    member.evaluate("() => window.dispatchEvent(new Event('offline'))")
    member.evaluate("() => window.dispatchEvent(new Event('online'))")

    member.get_by_role("button", name="Comment").click()
    expect(member.locator(".comment__body")).to_have_text(HALF_WRITTEN)


def test_the_panel_says_it_is_loading(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/boards/{board_id}", sign_in_as="member")

    # Hold the panel's own request open: the handler keeps the route
    # instead of answering it, so the gap lasts exactly as long as this
    # test wants rather than as long as a sleep guesses.
    held = {}
    member.route(f"**/tasks/{task_id}/panel", lambda route: held.setdefault("route", route))

    member.get_by_role("link", name=title).first.click()

    expect(member.locator("[data-loading]")).to_be_visible()
    expect(member.locator("[data-panel-content][aria-busy='true']")).to_be_visible()
    # Section 7.8: the shape of what is coming, not a blank screen.
    expect(member.locator(".loading-line").first).to_be_visible()

    held["route"].continue_()

    # And then the real thing, with the loading lines gone.
    expect(member.locator(".task-detail")).to_be_visible(timeout=10_000)
    expect(member.locator("[data-loading]")).to_have_count(0)


def test_a_panel_that_cannot_be_fetched_says_so_and_leaves_the_board(page_at, browser_people):
    """Section 7.8's error state, where there is nothing to show instead."""
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/boards/{board_id}", sign_in_as="member")
    member.route(f"**/tasks/{task_id}/panel", lambda route: route.abort())

    member.get_by_role("link", name=title).first.click()

    expect(member.locator("[data-board-message]")).to_contain_text("Check your connection")
    expect(member.locator("[data-task-panel]")).to_be_hidden()
    # The board is still there, exactly as it was.
    expect(member.get_by_role("link", name=title).first).to_be_visible()


def test_the_board_picker_and_the_sort_control_work(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, _task_id = make_board_and_task(admin, browser_people, title)

    member = page_at("/", sign_in_as="member")

    # Section 7.1's board picker: choosing takes you there.
    member.select_option("#board-picker", board_id)
    member.wait_for_url(re.compile(rf"/boards/{board_id}"))
    expect(member.get_by_role("link", name=title).first).to_be_visible()

    # And the sort control, which keeps everything else as it was.
    member.select_option("#sort", "due")
    member.wait_for_url(re.compile(r"sort=due"))
    expect(member.get_by_role("link", name=title).first).to_be_visible()


def test_the_profile_menu_opens_and_closes(page_at, browser_people):
    member = page_at("/", sign_in_as="member")
    menu = member.locator("[data-profile-menu]")
    panel = menu.locator(".menu__panel")

    expect(panel).to_be_hidden()
    menu.locator("summary").click()
    expect(panel).to_be_visible()
    expect(member.get_by_role("link", name="Sign out")).to_be_visible()

    member.keyboard.press("Escape")
    expect(panel).to_be_hidden()


def test_the_assignee_picker_can_be_searched(page_at, browser_people):
    admin = page_at("/tasks/new", sign_in_as="admin")
    one = browser_people["member"]["name"]
    two = browser_people["member_two"]["name"]

    expect(admin.get_by_label(one)).to_be_visible()
    expect(admin.get_by_label(two)).to_be_visible()

    admin.fill("#assignee-filter", two)
    expect(admin.get_by_label(two)).to_be_visible()
    expect(admin.get_by_label(one)).to_be_hidden()

    # Somebody already chosen stays on screen, whatever the filter says.
    admin.fill("#assignee-filter", "")
    admin.get_by_label(one).check()
    admin.fill("#assignee-filter", two)
    expect(admin.get_by_label(one)).to_be_visible()


def test_a_new_task_can_be_created_with_a_checklist(page_at, browser_people):
    admin = page_at("/boards/new", sign_in_as="admin")
    admin.fill("#name", f"Checklist board for {browser_people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", "Order the parts")
    admin.get_by_label(browser_people["member"]["name"]).check()

    for text in ("Ring the supplier", "Send the purchase order"):
        admin.fill("#new-checklist-item", text)
        admin.get_by_role("button", name="Add", exact=True).click()
        expect(admin.locator(".checklist__text", has_text=text)).to_be_visible()

    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))

    expect(admin.locator("[data-checklist-progress]")).to_have_text("0 of 2 done")
    expect(admin.locator(".checklist__text", has_text="Ring the supplier")).to_be_visible()


def test_the_form_counts_who_is_chosen_and_says_what_is_missing(page_at, browser_people):
    """docs/BOARD_DESIGN.md: the count is by the heading, the reason by the button."""
    admin = page_at("/boards/new", sign_in_as="admin")
    admin.fill("#name", f"Priority board for {browser_people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    count = admin.locator("[data-picker-count]")
    expect(count).to_be_hidden()
    admin.fill("#title", "Order the parts")
    expect(admin.get_by_role("radio", name="Normal")).to_be_checked()
    admin.get_by_role("radio", name="Urgent").check()

    admin.get_by_role("button", name="Create task").click()
    expect(admin.locator(".create__bar [data-form-error]")).to_contain_text("at least one person")

    admin.get_by_label(browser_people["member"]["name"]).check()
    expect(count).to_have_text("1")
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    expect(admin.locator(".task-facts")).to_contain_text("Urgent")

    # And the edit form opens on what was saved, with the files it lists.
    admin.goto(f"{admin.url}/edit")
    expect(admin.get_by_role("radio", name="Urgent")).to_be_checked()
    expect(count).to_have_text("1")
    expect(admin.get_by_role("link", name="Open the task")).to_be_visible()


def test_the_new_board_is_drawn_with_its_name_as_text(page_at):
    admin = page_at("/boards/new", sign_in_as="admin")
    preview = admin.locator(".board-preview__name")
    expect(preview).to_have_text("Your new board")
    admin.fill("#name", "<b>Holiday</b> Campaign")
    expect(preview).to_have_text("<b>Holiday</b> Campaign")
    admin.fill("#name", "")
    expect(preview).to_have_text("Your new board")
