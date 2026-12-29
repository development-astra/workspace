"""Live updates in a real browser (specification section 9).

Two rules are worth a real browser rather than a unit test:

    The browser calls /api/updates every 10 seconds while the tab is
    visible and immediately when it becomes visible again.

    A live update must never replace text the person is typing.

Both are about two people and a clock, so both are tested with two browser
contexts on the same task, one of them with a half-written comment in the
box.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

#: A tick is ten seconds; everything here allows for one plus the round trip.
TICK = 14_000

HALF_WRITTEN = "I have the PO number somewhere, give me a"


def make_board_and_task(admin, people, title: str) -> tuple[str, str]:
    admin.goto("/boards/new")
    admin.fill("#name", f"Live board for {people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_label(people["member_two"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return board_id, admin.url.rsplit("/", 1)[1]


def comment_as(page, text: str) -> None:
    page.locator("[data-comment-form] textarea").fill(text)
    page.get_by_role("button", name="Comment").click()
    expect(page.locator(".comment__body", has_text=text)).to_be_visible()


def test_a_comment_from_somebody_else_arrives_without_a_reload(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _, task_id = make_board_and_task(admin, browser_people, title)

    one = page_at(f"/tasks/{task_id}", sign_in_as="member")
    two = page_at(f"/tasks/{task_id}", sign_in_as="member_two")

    expect(one.locator("[data-comments-empty]")).to_be_visible()

    # Nobody is working on it, so both assignees may comment (assumption A2).
    comment_as(two, "Dana says the PO is raised.")

    # No reload here: the first person's page is the one it was.
    expect(one.locator(".comment__body")).to_have_text("Dana says the PO is raised.", timeout=TICK)


def test_the_unread_badge_keeps_up(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    one = page_at(f"/tasks/{task_id}", sign_in_as="member")
    # Section 9's first row: being put on a task is itself a notification.
    expect(one.locator(".sidebar [data-unread]")).to_have_text("1")

    one.get_by_role("button", name="Start").click()
    expect(one.get_by_role("button", name="Complete")).to_be_visible()

    # Away from the task, on a page that knows nothing about it.
    one.goto(f"/boards/{board_id}")
    badge = one.locator(".sidebar [data-unread]")
    expect(badge).to_have_text("1")

    # Section 9: a comment tells the current worker.
    comment_as(admin, "Dana says the PO is raised.")

    expect(badge).to_have_text("2", timeout=TICK)


def test_a_live_update_never_replaces_text_being_typed(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _, task_id = make_board_and_task(admin, browser_people, title)

    one = page_at(f"/tasks/{task_id}", sign_in_as="member")
    two = page_at(f"/tasks/{task_id}", sign_in_as="member_two")

    box = one.locator("[data-comment-form] textarea")
    box.fill(HALF_WRITTEN)

    comment_as(two, "Dana says the PO is raised.")

    # A tick and a half goes by. The half-written comment is still there,
    # word for word, and the redraw it would have cost has been held back.
    one.wait_for_timeout(TICK)
    expect(box).to_have_value(HALF_WRITTEN)

    # Once it is sent, the page catches up with everything it was holding.
    one.get_by_role("button", name="Comment").click()
    expect(one.locator(".comment__body", has_text="Dana says")).to_be_visible(timeout=TICK)
    expect(one.locator(".comment__body", has_text="give me a")).to_be_visible()


def test_a_half_written_handover_note_is_not_taken_away(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _board_id, task_id = make_board_and_task(admin, browser_people, title)

    one = page_at(f"/tasks/{task_id}", sign_in_as="member")
    one.get_by_role("button", name="Start").click()
    expect(one.get_by_role("button", name="Hand over")).to_be_visible()

    one.get_by_role("button", name="Hand over").click()
    note = one.locator('[data-handover-dialog] [name="done"]')
    expect(note).to_be_visible()
    note.fill("Rang them twice and left a message with")

    # Meanwhile the admin changes something about the task, which is exactly
    # the sort of change the poller would redraw.
    admin.goto(f"/tasks/{task_id}/edit")
    admin.fill("#title", "Chase the October invoice urgently")
    admin.get_by_role("button", name="Save task").click()

    one.wait_for_timeout(TICK)
    expect(note).to_have_value("Rang them twice and left a message with")
