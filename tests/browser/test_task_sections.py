"""The checklist, a file and a comment, in a real browser (sections 7.4, 11).

Section 11 is only really proved end to end: the file goes up through the
form, comes back through a signed link that the application made, and
arrives as a download rather than as a page. The checklist and the comment
are here for the same reason - they are the parts of a task that change
without the task itself changing, and a card has to notice.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def make_board_and_task(admin, people, title: str) -> tuple[str, str]:
    admin.goto("/boards/new")
    admin.fill("#name", f"Pieces board for {people['member']['name']}")
    admin.get_by_role("button", name="Create board").click()
    admin.wait_for_url(re.compile(r"/boards/\d+$"))
    board_id = re.search(r"/boards/(\d+)", admin.url).group(1)

    admin.goto(f"/tasks/new?board={board_id}")
    admin.fill("#title", title)
    admin.get_by_label(people["member"]["name"]).check()
    admin.get_by_role("button", name="Create task").click()
    admin.wait_for_url(re.compile(r"/tasks/\d+$"))
    return board_id, admin.url.rsplit("/", 1)[1]


def test_the_admin_builds_a_checklist_and_the_worker_ticks_it(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    admin.goto(f"/tasks/{task_id}")
    for text in ("Ring reception", "Get the PO number"):
        admin.fill(f"#new-item-{task_id}", text)
        admin.get_by_role("button", name="Add", exact=True).click()
        expect(admin.locator(".checklist__text", has_text=text)).to_be_visible()
    expect(admin.locator("[data-checklist-progress]")).to_have_text("0 of 2 done")

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")

    # Section 3: an assignee who is not working reads it but cannot tick.
    expect(member.locator(".checklist__tick").first).to_be_disabled()

    member.get_by_role("button", name="Start").click()
    expect(member.locator(".checklist__tick").first).to_be_enabled()

    member.locator(".checklist__tick").first.check()
    expect(member.locator("[data-checklist-progress]")).to_have_text("1 of 2 done")

    # Section 7.3: the card carries the same progress.
    member.goto(f"/boards/{board_id}")
    expect(member.get_by_text("1/2")).to_be_visible()


def test_a_file_goes_up_and_comes_back_as_a_download(page_at, browser_people, tmp_path):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")
    member.get_by_role("button", name="Start").click()
    expect(member.locator("[data-files-form]")).to_be_visible()

    quote = tmp_path / "quote.pdf"
    quote.write_bytes(b"%PDF-1.4\nThe quote is 400.\n%%EOF\n")

    member.locator("[data-files-form] input[type=file]").set_input_files(str(quote))
    member.get_by_role("button", name="Upload").click()
    expect(member.locator(".file__name")).to_have_text("quote.pdf")

    # Section 11: the link is the attachment's id, never its storage key,
    # and what comes back is a download.
    with member.expect_download() as caught:
        member.locator(".file__name").click()
    download = caught.value
    assert download.suggested_filename == "quote.pdf"

    landed = tmp_path / "came-back.pdf"
    download.save_as(str(landed))
    assert landed.read_bytes() == quote.read_bytes()


def test_an_svg_is_refused_with_a_reason(page_at, browser_people, tmp_path):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    _, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")
    member.get_by_role("button", name="Start").click()

    nasty = tmp_path / "logo.svg"
    nasty.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')

    member.locator("[data-files-form] input[type=file]").set_input_files(str(nasty))
    member.get_by_role("button", name="Upload").click()

    # Section 11 refuses SVG outright, and the person is told why.
    expect(member.locator("[data-files-error]")).to_be_visible()
    expect(member.locator("[data-files-empty]")).to_be_visible()


def test_a_comment_can_be_written_edited_and_removed(page_at, browser_people):
    title = "Chase the October invoice"
    admin = page_at("/boards", sign_in_as="admin")
    board_id, task_id = make_board_and_task(admin, browser_people, title)

    member = page_at(f"/tasks/{task_id}", sign_in_as="member")
    member.locator("[data-comment-form] textarea").fill("Rang them, no answer.")
    member.get_by_role("button", name="Comment").click()
    expect(member.locator(".comment__body")).to_have_text("Rang them, no answer.")

    member.get_by_role("button", name="Edit").click()
    member.locator(".comment textarea").fill("Rang them twice, no answer.")
    member.get_by_role("button", name="Save").click()
    expect(member.locator(".comment__body")).to_have_text("Rang them twice, no answer.")
    expect(member.locator(".comment__head")).to_contain_text("edited")

    # Section 7.3: the card counts it.
    member.goto(f"/boards/{board_id}")
    expect(member.locator(".task-card__numbers")).to_contain_text("1")

    member.goto(f"/tasks/{task_id}")
    member.get_by_role("button", name="Delete").click()
    expect(member.locator("[data-comments-empty]")).to_be_visible()
