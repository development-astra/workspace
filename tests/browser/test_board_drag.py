"""Dragging a card (specification section 7.3).

Dragging is a shortcut for an action, so these check the two halves of that
sentence: a drag that matches a change section 4.2 allows carries it out,
and a drag that does not puts the card back and says why. The dialogs the
drag opens are the same ones the buttons open, which test 24 already walks
through, so they are not repeated here.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

# Four 360px columns and three 24px gaps need 1512px of board, which is more
# than a 1440px window leaves beside the 248px sidebar. In a real browser
# SortableJS scrolls the board when the pointer nears its edge; a scripted
# drag of five moves does not give the auto-scroller enough frames. So a drag
# that has to reach the far column is made in a window wide enough to show
# every column at once. The rule under test is the same either way.
WIDE = {"width": 1900, "height": 900}


def build_board(admin, people, title: str) -> str:
    """Board names are unique, so each test names its own after its people."""
    admin.goto("/boards/new")
    admin.fill("#name", f"Drag board for {people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_label(people["member_two"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return board_id


def add_task(admin, board_id: str, people, title: str) -> None:
    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))


def drag_onto(page, card, target) -> None:
    """Drop one card on top of another, to put it above that one."""
    handle = card.locator("[data-drag-handle]")
    handle.hover()
    page.mouse.down()
    box = target.bounding_box()
    for step in range(1, 6):
        start = handle.bounding_box()
        page.mouse.move(
            start["x"] + (box["x"] + box["width"] / 2 - start["x"]) * step / 5,
            start["y"] + (box["y"] + 6 - start["y"]) * step / 5,
        )
    page.mouse.up()


def titles_in(page, column: str) -> list[str]:
    return page.locator(f'[data-column="{column}"] .task-card__title').all_inner_texts()


def drag(page, card, column) -> None:
    """A real drag: SortableJS listens for the moves, not for a single drop."""
    handle = card.locator("[data-drag-handle]")
    handle.hover()
    page.mouse.down()

    target = column.bounding_box()
    middle = (target["x"] + target["width"] / 2, target["y"] + 20)
    # Several small moves, because one jump looks like no gesture at all.
    for step in range(1, 6):
        start = handle.bounding_box()
        page.mouse.move(
            start["x"] + (middle[0] - start["x"]) * step / 5,
            start["y"] + (middle[1] - start["y"]) * step / 5,
        )
    page.mouse.up()


def test_dragging_a_card_into_in_progress_starts_it(page_at, browser_people):
    title = "Order the parts"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, title)

    member = page_at(f"/boards/{board_id}", sign_in_as="member")
    card = member.locator(".task-card").filter(has_text=title)
    drag(member, card, member.locator('[data-column="in_progress"]'))

    expect(member.locator('[data-column="in_progress"]').get_by_text(title)).to_be_visible()
    expect(member.get_by_text("You are working on this")).to_be_visible()


def test_a_move_the_rules_do_not_allow_puts_the_card_back(page_at, browser_people):
    """Section 7.3: "Not allowed, card returns with a short reason"."""
    title = "Send the quote"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, title)

    member = page_at(f"/boards/{board_id}", sign_in_as="member", viewport=WIDE)
    card = member.locator(".task-card").filter(has_text=title)
    drag(member, card, member.locator('[data-column="done"]'))

    expect(member.locator('[data-column="todo"]').get_by_text(title)).to_be_visible()
    expect(member.locator('[data-column="done"]').get_by_text(title)).to_have_count(0)
    reason = member.locator("[data-board-message]")
    expect(reason).to_have_text("Start a task before you complete it.")
    # Section 8.6: and it is announced politely, not only drawn.
    expect(member.locator("#live-region")).to_have_text("Start a task before you complete it.")


def test_a_locked_card_has_nothing_to_drag(page_at, browser_people):
    """Section 7.3: a locked card stays readable and cannot be dragged."""
    title = "Check the delivery"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, title)

    first = page_at(f"/boards/{board_id}", sign_in_as="member")
    first.get_by_role("link", name=title).first.click()
    panel = first.locator("[data-task-panel]")
    panel.get_by_role("button", name="Start").click()
    expect(panel.get_by_text("You are working on this")).to_be_visible()

    second = page_at(f"/boards/{board_id}", sign_in_as="member_two")
    locked = second.locator(".task-card.is-locked").filter(has_text=title)
    expect(locked).to_be_visible()
    expect(locked.locator("[data-drag-handle]")).to_be_hidden()

    # It still reads as a card, with the title and who holds it.
    expect(locked.get_by_text(title)).to_be_visible()
    expect(
        locked.get_by_text(f"{browser_people['member']['name']} is working on this")
    ).to_be_visible()


def test_an_admin_reorders_a_column(page_at, browser_people):
    """Section 7.3: "Admins can drag to reorder within a column"."""
    first = "Collect the keys"
    second = "Lock the gate"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, first)
    add_task(admin, board_id, browser_people, second)

    admin.goto(f"/boards/{board_id}")
    assert titles_in(admin, "todo") == [first, second]

    drag_onto(
        admin,
        admin.locator(".task-card").filter(has_text=second),
        admin.locator(".task-card").filter(has_text=first),
    )
    expect(admin.locator('[data-column="todo"] .task-card').first).to_contain_text(second)

    # And it stays that way, because the server was told.
    admin.reload()
    assert titles_in(admin, "todo") == [second, first]


def test_a_member_cannot_reorder_a_column(page_at, browser_people):
    first = "Count the float"
    second = "Wipe the counter"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, first)
    add_task(admin, board_id, browser_people, second)

    member = page_at(f"/boards/{board_id}", sign_in_as="member")
    drag_onto(
        member,
        member.locator(".task-card").filter(has_text=second),
        member.locator(".task-card").filter(has_text=first),
    )
    expect(member.locator("[data-board-message]")).to_have_text(
        "Only an admin can change the order of a column."
    )
    member.reload()
    assert titles_in(member, "todo") == [first, second]
