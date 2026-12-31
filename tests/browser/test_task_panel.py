"""The task window's own shape (docs/BOARD_DESIGN.md, D126 and D127)."""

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
            head: dialog.querySelector('.task-detail__lead').getBoundingClientRect().top
              - dialog.getBoundingClientRect().top,
            left: dialog.getBoundingClientRect().left,
            right: window.innerWidth - dialog.getBoundingClientRect().right,
          };
        }"""
    )
    assert sizes["dialog"] <= 0, "the dialog has a second scrollbar"
    assert sizes["body"] > 0, "nothing to scroll, so this proves nothing"
    assert sizes["head"] <= 1, "the actions scrolled away"
    assert abs(sizes["left"] - sizes["right"]) <= 1, "not in the middle"


def test_a_comment_can_be_edited_as_soon_as_the_panel_opens(panel):
    panel.locator(".comment__menu summary").click()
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
    panel.locator(".task-detail__title").hover()
    expect(cross).to_have_css("opacity", "0")
    row.locator(".checklist__tick").focus()
    panel.keyboard.press("Tab")
    expect(cross).to_be_focused()
    expect(cross).to_have_css("opacity", "1")


def test_pressing_the_dimmed_board_closes_it_unless_a_comment_is_started(panel):
    window = panel.locator("[data-task-panel]")
    box = panel.get_by_label("Write a comment")
    box.fill("Half a thought")
    panel.mouse.click(20, 400)
    expect(window).to_be_visible()
    expect(box).to_have_value("Half a thought")

    box.fill("")
    panel.mouse.click(20, 400)
    expect(window).to_be_hidden()
    expect(panel).to_have_url(re.compile(r"/boards/\d+$"))


def test_completed_items_can_be_hidden_and_it_is_remembered(panel):
    panel.locator(".checklist__tick").first.check()
    expect(panel.locator("[data-checklist-progress]")).to_have_text("1 of 12 done")
    panel.get_by_role("button", name="Hide completed").click()
    expect(panel.locator(".checklist__item:visible")).to_have_count(11)

    panel.reload()
    expect(panel.locator(".checklist__item:visible")).to_have_count(11)
    panel.get_by_role("button", name="Show completed").click()
    expect(panel.locator(".checklist__item:visible")).to_have_count(12)


def test_a_file_goes_up_when_it_is_chosen_and_the_list_opens(panel, tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("The quote is 400.")
    with panel.expect_file_chooser() as chooser:
        panel.get_by_role("button", name="Add a file").click()
    chooser.value.set_files(str(note))
    expect(panel.get_by_role("link", name="note.txt")).to_be_visible()
    expect(panel.locator("[data-files-count]")).to_have_text("1")


def test_the_tabs_show_one_part_and_are_remembered_by_a_redraw(panel):
    files = panel.locator("[data-files-section]")
    checklist = panel.locator("[data-checklist-section]")
    expect(files).to_be_visible()
    expect(checklist).to_be_visible()

    panel.get_by_role("tab", name="Attachments").click()
    expect(files).to_be_visible()
    expect(checklist).to_be_hidden()
    panel.keyboard.press("ArrowRight")
    tab = panel.get_by_role("tab", name="Checklist")
    expect(tab).to_be_focused()
    expect(files).to_be_hidden()

    panel.locator(".checklist__tick").first.check()
    expect(tab).to_contain_text("1 of 12 done")

    panel.get_by_role("tab", name="Activity").click()
    expect(panel.locator(".history__list")).to_be_visible()
    expect(panel.get_by_label("Write a comment")).to_be_hidden()

    # Saving a card fetches the whole task again.
    panel.locator(".fact--priority summary").click()
    panel.get_by_role("radio", name="High").check()
    panel.locator(".fact--priority").get_by_role("button", name="Save").click()
    expect(panel.locator(".fact--priority .fact__value")).to_contain_text("High")
    expect(tab).to_have_attribute("aria-selected", "true")
    expect(panel.locator(".history__list")).to_be_visible()


def test_an_admin_changes_the_date_and_escape_closes_only_the_menu(panel):
    window = panel.locator("[data-task-panel]")
    summary = panel.locator(".fact--due summary")
    summary.click()
    expect(panel.get_by_label("Due date")).to_be_visible()
    summary.focus()
    panel.keyboard.press("Escape")
    expect(panel.get_by_label("Due date")).to_be_hidden()
    expect(window).to_be_visible()

    summary.click()
    panel.get_by_label("Due date").fill("2031-03-04")
    panel.locator(".fact--due").get_by_role("button", name="Save").click()
    expect(panel.locator(".fact--due .fact__value")).to_contain_text("04 Mar 2031")

    # The last person cannot be taken off, and the reason is said.
    panel.locator(".fact--assignees summary").click()
    panel.locator(".fact--assignees input:checked").uncheck()
    panel.locator(".fact--assignees").get_by_role("button", name="Save").click()
    expect(panel.locator("[data-task-message]")).to_be_visible()


def test_a_tip_that_is_closed_stays_closed(panel):
    tip = panel.locator("[data-hint]")
    expect(tip).to_be_visible()
    panel.get_by_role("button", name="Hide this tip").click()
    expect(tip).to_be_hidden()
    panel.reload()
    expect(panel.locator(".task-detail__title")).to_be_visible()
    expect(tip).to_be_hidden()


def test_the_link_to_a_task_is_copied(panel):
    panel.context.grant_permissions(["clipboard-read", "clipboard-write"])
    panel.get_by_role("button", name="Copy the link to this task").click()
    expect(panel.locator("[data-copied-icon]")).to_be_visible()
    assert panel.evaluate("() => navigator.clipboard.readText()") == panel.url
