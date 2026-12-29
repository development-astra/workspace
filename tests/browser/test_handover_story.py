"""Specification tests 24 and 25: the whole point of the product.

24. The full story: an admin assigns two members, the first starts, the
    second sees it locked, the first hands over with a note, and the second
    finishes.
25. The same actions using only the keyboard.

These go through the real screens in a real browser. Nothing is set up
behind the application's back: the board and the task are made on the admin
form, and each member works in their own browser context, because that is
how two people on two laptops actually meet in the middle of a shift.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

DONE_TEXT = "Rang them twice and left a message with reception."
NOT_DONE_TEXT = "No purchase order number yet. Ask for Dana."


# ---- Helpers --------------------------------------------------------------


def board_id_from(url: str) -> str:
    match = re.search(r"/boards/(\d+)", url)
    assert match, f"Not a board address: {url}"
    return match.group(1)


def make_board_and_task(admin, people, title: str) -> tuple[str, str]:
    """An admin makes a board and puts both members on one task (section 7.5)."""
    admin.goto("/boards/new")
    admin.fill("#name", "Story board")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = board_id_from(admin.url)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_label(people["member_two"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return board_id, admin.url.rsplit("/", 1)[1]


def open_the_panel(page, title: str):
    """Click a card open and wait for the panel (section 7.4)."""
    page.get_by_role("link", name=title).first.click()
    panel = page.locator("[data-task-panel]")
    expect(panel).to_be_visible()
    return panel


def press_tab_until_focused(page, locator, limit: int = 160) -> None:
    """Walk the tab order to an element, the way a keyboard user would.

    This is the test: if the element cannot be reached by tabbing it is not
    usable by keyboard, whatever it looks like (section 8.6).
    """
    for _ in range(limit):
        if locator.evaluate("element => element === document.activeElement"):
            return
        page.keyboard.press("Tab")
    raise AssertionError(f"{locator} is not reachable with the Tab key")


# ---- Test 24 --------------------------------------------------------------


def test_the_full_story_with_a_pointer(page_at, browser_people):
    title = "Chase the October invoice"
    one_name = browser_people["member"]["name"]
    two_name = browser_people["member_two"]["name"]

    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    # --- The first member starts it -------------------------------------
    first = page_at(f"/boards/{board_id}", sign_in_as="member")
    expect(first.get_by_role("link", name=title)).to_be_visible()

    panel = open_the_panel(first, title)
    # Section 7.4: the address changes, so the open task can be shared.
    expect(first).to_have_url(re.compile(rf"/tasks/{task_id}$"))

    panel.get_by_role("button", name="Start").click()
    expect(panel.get_by_text("You are working on this")).to_be_visible()

    # --- The second member finds it locked -------------------------------
    second = page_at(f"/boards/{board_id}", sign_in_as="member_two")
    expect(second.get_by_text(f"{one_name} is working on this").first).to_be_visible()

    locked_panel = open_the_panel(second, title)
    expect(
        locked_panel.get_by_text(
            f"{one_name} is working on this task. You can start it once it is handed over."
        )
    ).to_be_visible()
    # Section 7.4: the same content, with the inputs removed.
    expect(locked_panel.get_by_role("button", name="Start")).to_have_count(0)

    # --- The first member hands it over, with a note ----------------------
    panel.get_by_role("button", name="Hand over").click()
    dialog = first.locator("[data-handover-dialog]")
    expect(dialog).to_be_visible()

    dialog.get_by_label("What is done").fill(DONE_TEXT)
    dialog.get_by_label("What is not done").fill(NOT_DONE_TEXT)
    expect(dialog.get_by_label("Hand over to")).to_contain_text(two_name)
    dialog.get_by_role("button", name="Hand over").click()

    expect(panel.get_by_text(f"Reserved for {two_name}")).to_be_visible()

    # --- The second member picks it up and finishes it --------------------
    second.goto(f"/boards/{board_id}")
    expect(second.get_by_text("Ready for you").first).to_be_visible()

    picked_up = open_the_panel(second, title)
    # Section 4.8: the note is the first thing the next person reads.
    expect(picked_up.get_by_text(DONE_TEXT)).to_be_visible()
    expect(picked_up.get_by_text(NOT_DONE_TEXT)).to_be_visible()

    picked_up.get_by_role("button", name="Start").click()
    expect(picked_up.get_by_text("You are working on this")).to_be_visible()

    picked_up.get_by_role("button", name="Complete").click()
    expect(picked_up.get_by_text("Done", exact=True).first).to_be_visible()

    # And the board agrees: the card is in Done.
    second.goto(f"/boards/{board_id}")
    done_column = second.locator('[data-column="done"]')
    expect(done_column.get_by_role("link", name=title)).to_be_visible()


# ---- Test 25 --------------------------------------------------------------


def test_the_same_story_with_only_a_keyboard(page_at, browser_people):
    """Nothing here is clicked. Tab, Space, Enter, Escape and typing only."""
    title = "Book the venue"
    one_name = browser_people["member"]["name"]
    two_name = browser_people["member_two"]["name"]

    # --- The admin builds it with the keyboard ----------------------------
    admin = page_at("/boards/new", sign_in_as="admin")
    press_tab_until_focused(admin, admin.locator("#name"))
    admin.keyboard.type("Keyboard board")
    press_tab_until_focused(admin, admin.get_by_role("button", name="Create board"))
    admin.keyboard.press("Enter")
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = board_id_from(admin.url)

    admin.goto(f"/tasks/new?board={board_id}")
    press_tab_until_focused(admin, admin.locator("#title"))
    admin.keyboard.type(title)
    press_tab_until_focused(admin, admin.get_by_label(one_name))
    admin.keyboard.press("Space")
    press_tab_until_focused(admin, admin.get_by_label(two_name))
    admin.keyboard.press("Space")
    press_tab_until_focused(admin, admin.get_by_role("button", name="Create task"))
    admin.keyboard.press("Enter")
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    task_id = admin.url.rsplit("/", 1)[1]

    # --- The first member starts it ---------------------------------------
    first = page_at(f"/boards/{board_id}", sign_in_as="member")
    card_link = first.get_by_role("link", name=title).first
    press_tab_until_focused(first, card_link)
    first.keyboard.press("Enter")

    panel = first.locator("[data-task-panel]")
    expect(panel).to_be_visible()
    expect(first).to_have_url(re.compile(rf"/tasks/{task_id}$"))

    # Section 7.4: Escape dismisses it and focus returns to the card.
    first.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(first).to_have_url(re.compile(rf"/boards/{board_id}"))
    assert card_link.evaluate("element => element === document.activeElement")

    first.keyboard.press("Enter")
    expect(panel).to_be_visible()

    start = panel.get_by_role("button", name="Start")
    press_tab_until_focused(first, start)
    first.keyboard.press("Enter")
    expect(panel.get_by_text("You are working on this")).to_be_visible()

    # --- The second member finds it locked --------------------------------
    second = page_at(f"/boards/{board_id}", sign_in_as="member_two")
    second_link = second.get_by_role("link", name=title).first
    press_tab_until_focused(second, second_link)
    second.keyboard.press("Enter")
    locked_panel = second.locator("[data-task-panel]")
    expect(
        locked_panel.get_by_text(
            f"{one_name} is working on this task. You can start it once it is handed over."
        )
    ).to_be_visible()

    # --- The first member hands it over -----------------------------------
    hand_over = panel.get_by_role("button", name="Hand over")
    press_tab_until_focused(first, hand_over)
    first.keyboard.press("Enter")

    dialog = first.locator("[data-handover-dialog]")
    expect(dialog).to_be_visible()
    # The dialog puts the cursor in the first box, so typing starts there.
    first.keyboard.type(DONE_TEXT)
    press_tab_until_focused(first, dialog.get_by_label("What is not done"))
    first.keyboard.type(NOT_DONE_TEXT)
    # One other assignee, so the list already names them.
    press_tab_until_focused(first, dialog.get_by_role("button", name="Hand over"))
    first.keyboard.press("Enter")

    expect(panel.get_by_text(f"Reserved for {two_name}")).to_be_visible()

    # --- The second member picks it up and finishes it --------------------
    second.goto(f"/boards/{board_id}")
    picked_link = second.get_by_role("link", name=title).first
    press_tab_until_focused(second, picked_link)
    second.keyboard.press("Enter")

    picked_up = second.locator("[data-task-panel]")
    expect(picked_up).to_be_visible()
    expect(picked_up.get_by_text(DONE_TEXT)).to_be_visible()

    start_again = picked_up.get_by_role("button", name="Start")
    press_tab_until_focused(second, start_again)
    second.keyboard.press("Enter")
    expect(picked_up.get_by_text("You are working on this")).to_be_visible()

    complete = picked_up.get_by_role("button", name="Complete")
    press_tab_until_focused(second, complete)
    second.keyboard.press("Enter")

    second.goto(f"/boards/{board_id}")
    done_column = second.locator('[data-column="done"]')
    expect(done_column.get_by_role("link", name=title)).to_be_visible()
