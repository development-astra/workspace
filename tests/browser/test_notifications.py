"""Reading notifications in place (docs/BOARD_DESIGN.md, D125)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


@pytest.fixture()
def told(page_at, browser_people):
    """The member's notifications, after being put on two tasks."""
    admin = page_at("/boards/new", sign_in_as="admin")
    member = browser_people["member"]["name"]
    admin.fill("#name", f"News for {member}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = admin.url.rsplit("/", 1)[1]
    for title in ("Order the parts", "Ring the printer"):
        admin.goto(f"/tasks/new?board={board_id}")
        admin.fill("#title", title)
        admin.get_by_label(member).check()
        admin.get_by_role("button", name="Create task").click()
        admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return page_at("/notifications", sign_in_as="member")


def test_one_is_marked_read_without_leaving_the_place(told):
    expect(told.locator(".is-unread")).to_have_count(2)
    told.get_by_role("button", name="Mark as read: Ring the printer").click()
    expect(told.locator(".is-unread")).to_have_count(1)
    expect(told.locator(".notice-tabs [data-unread]")).to_have_text("1")
    # The keyboard is on the next one, not lost with the button it pressed.
    expect(told.get_by_role("button", name="Mark as read: Order the parts")).to_be_focused()
    told.keyboard.press("Enter")
    expect(told.locator(".is-unread")).to_have_count(0)
    expect(told.get_by_role("button", name="Mark all as read")).to_have_count(0)

    told.reload()
    expect(told.locator(".notice-row")).to_have_count(2)
    expect(told.locator(".is-unread")).to_have_count(0)


def test_pressing_anywhere_on_a_row_opens_the_task_and_reads_the_line(told):
    row = told.locator(".notice-row", has_text="Order the parts")
    # The title's link is stretched over the row, so it takes this press.
    row.locator(".notice-row__icon").click(force=True)
    told.wait_for_url(re.compile(r"/tasks/\d+$"))
    told.goto("/notifications?show=unread")
    expect(told.locator(".notice-row")).to_have_count(1)
    expect(told.get_by_text("Ring the printer")).to_be_visible()
