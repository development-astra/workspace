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

# A drag that has to reach the far column is made in a window with room to
# spare, so SortableJS never starts scrolling the board under a scripted
# pointer. The rule under test is the same at any width.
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


def move_in_steps(page, start, end) -> None:
    """Several small moves, because one jump looks like no gesture at all.

    ``start`` is measured before the button goes down: from then on the page
    holds two of the card, the one in hand and the slot it would land in.
    """
    for step in range(1, 6):
        page.mouse.move(
            start["x"] + (end[0] - start["x"]) * step / 5,
            start["y"] + (end[1] - start["y"]) * step / 5,
        )
    # SortableJS looks at what is under the pointer every 50ms, so a hand that
    # stops before it lets go is part of the gesture.
    page.wait_for_timeout(150)


def drag_onto(page, card, target) -> None:
    """Drop one card on top of another, to put it above that one."""
    handle = card.locator("[data-drag-handle]")
    handle.hover()
    start = handle.bounding_box()
    box = target.bounding_box()
    page.mouse.down()
    move_in_steps(page, start, (box["x"] + box["width"] / 2, box["y"] + 6))
    page.mouse.up()


def titles_in(page, column: str) -> list[str]:
    return page.locator(f'[data-column="{column}"] .task-card__title').all_inner_texts()


def drag(page, card, column) -> None:
    """A real drag: SortableJS listens for the moves, not for a single drop."""
    handle = card.locator("[data-drag-handle]")
    handle.hover()
    start = handle.bounding_box()
    target = column.bounding_box()
    page.mouse.down()
    move_in_steps(page, start, (target["x"] + target["width"] / 2, target["y"] + 20))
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


def test_the_card_in_hand_leaves_a_slot_where_it_would_land(page_at, browser_people):
    """docs/BOARD_DESIGN.md: the card follows the pointer over a dashed slot."""
    title = "Label the boxes"
    admin = page_at("/boards", sign_in_as="admin")
    board_id = build_board(admin, browser_people, title)

    member = page_at(f"/boards/{board_id}", sign_in_as="member")
    handle = member.locator(".task-card").filter(has_text=title).locator("[data-drag-handle]")
    handle.hover()
    start = handle.bounding_box()
    target = member.locator('[data-column="in_progress"]').bounding_box()
    member.mouse.down()
    move_in_steps(member, start, (target["x"] + target["width"] / 2, target["y"] + 20))

    expect(member.locator(".task-card--dragging").get_by_text(title)).to_be_visible()
    slot = member.locator('[data-column="in_progress"] .task-card--ghost')
    expect(slot).to_have_css("border-top-style", "dashed")

    # Let go where it started: nothing happened, and nothing is left behind.
    member.mouse.move(start["x"] + 4, start["y"] + 4, steps=5)
    member.mouse.up()
    expect(member.locator(".task-card--dragging")).to_have_count(0)
    expect(member.locator('[data-column="todo"]').get_by_text(title)).to_be_visible()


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
