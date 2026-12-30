"""The task panel's own shape (docs/BOARD_DESIGN.md, D126)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


@pytest.fixture()
def panel(page_at, browser_people):
    """A task with a checklist and a comment, opened from its board."""
    page = page_at("/boards/new", sign_in_as="admin")
    member = browser_people["member"]["name"]
    page.fill("#name", f"Panel for {member}")
    page.get_by_role("button", name="Create board").click()
    page.wait_for_url(re.compile(r"/boards/\d+$"))
    board = page.url
    page.goto(f"/tasks/new?board={board.rsplit('/', 1)[1]}")
    page.fill("#title", "Order the parts")
    page.get_by_label(member).check()
    page.get_by_role("button", name="Create task").click()
    page.wait_for_url(re.compile(r"/tasks/\d+$"))
    for step in range(12):
        page.get_by_label("Add a checklist item").fill(f"Step {step}")
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.locator(".checklist__item")).to_have_count(step + 1)
    page.get_by_label("Write a comment").fill("Ring them first.")
    page.get_by_role("button", name="Comment").click()
    expect(page.locator(".comment")).to_have_count(1)

    page.goto(board)
    page.get_by_role("link", name="Order the parts").first.click()
    expect(page.locator("[data-task-panel] .task-detail")).to_be_visible()
    return page


def test_only_the_body_scrolls_and_the_head_stays(panel):
    sizes = panel.evaluate(
        """() => {
          const dialog = document.querySelector('[data-task-panel]');
          const body = dialog.querySelector('.panel__body');
          body.scrollTop = body.scrollHeight;
          dialog.scrollTop = 999;
          return {
            dialog: dialog.scrollHeight - dialog.clientHeight,
            body: body.scrollHeight - body.clientHeight,
            head: dialog.querySelector('.panel__head').getBoundingClientRect().top,
          };
        }"""
    )
    assert sizes["dialog"] <= 0, "the dialog has a second scrollbar"
    assert sizes["body"] > 0, "nothing to scroll, so this proves nothing"
    assert sizes["head"] == 0


def test_a_comment_can_be_edited_as_soon_as_the_panel_opens(panel):
    panel.locator("[data-edit-comment]").click()
    box = panel.locator("[data-comment-edit] textarea")
    expect(box).to_have_value("Ring them first.")
    expect(box).to_be_focused()
    box.fill("Ring them after lunch.")
    panel.get_by_role("button", name="Save").click()
    expect(panel.locator(".comment__body")).to_have_text("Ring them after lunch.")


def test_the_cross_on_a_row_is_found_by_pointer_and_by_keyboard(panel):
    row = panel.locator(".checklist__item").first
    cross = row.get_by_role("button")
    expect(cross).to_have_css("opacity", "0")
    row.hover()
    expect(cross).to_have_css("opacity", "1")
    panel.locator(".panel__head").hover()
    expect(cross).to_have_css("opacity", "0")
    row.locator(".checklist__tick").focus()
    panel.keyboard.press("Tab")
    expect(cross).to_be_focused()
    expect(cross).to_have_css("opacity", "1")
