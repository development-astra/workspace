"""Checklist, files and comments on a task (sections 3, 7.4 and 11).

The rules themselves are proved against the services; these check the
screen keeps to them: that the three sections are drawn in the order
section 7.4 gives, and that a person who may not change something is not
offered a control that could only ever be refused.
"""

from __future__ import annotations

import io

import pytest

from app.extensions import db
from app.services import attachments as attachment_service
from app.services import checklist as checklist_service
from app.services import comments as comment_service
from tests.factories import make_admin, make_board, make_member, make_task


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {"admin": admin, "maria": maria, "sam": sam, "board": board, "task": task}


def page(client, task_id: int) -> str:
    response = client.get(f"/tasks/{task_id}")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def panel(client, task_id: int) -> str:
    response = client.get(f"/tasks/{task_id}/panel")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def start(signed_in, person, task_id: int) -> None:
    response = signed_in(person).post(f"/api/tasks/{task_id}/start", json={})
    assert response.status_code == 200, response.get_data(as_text=True)


# ---- The order of section 7.4 --------------------------------------------


class TestTheOrder:
    def test_files_then_checklist_then_activity_then_history(self, signed_in, world):
        body = page(signed_in(world["maria"]), world["task"].id)
        places = [
            body.index(">Description<") if ">Description<" in body else 0,
            body.index("data-files-section"),
            body.index("data-checklist-section"),
            body.index("data-comments-section"),
            body.index("Show history"),
        ]
        assert places == sorted(places)

    def test_the_panel_and_the_page_say_the_same_things(self, signed_in, world):
        client = signed_in(world["maria"])
        for marker in ("data-checklist-section", "data-files-section", "data-comments-section"):
            assert marker in page(client, world["task"].id)
            assert marker in panel(client, world["task"].id)


# ---- Checklist ------------------------------------------------------------


class TestChecklist:
    def test_an_empty_one_says_so(self, signed_in, world):
        assert "Nothing on the checklist yet." in page(signed_in(world["maria"]), world["task"].id)

    def test_progress_is_a_number_and_not_only_a_bar(self, signed_in, world):
        for text, done in (("Call them", True), ("Send the PO", False)):
            item = checklist_service.add_item(world["task"], text, actor=world["admin"], now=_now())
            if done:
                checklist_service.set_done(item, True, actor=world["admin"], now=_now())
        db.session.commit()

        body = page(signed_in(world["maria"]), world["task"].id)
        assert "1 of 2 done" in body
        assert 'value="1"' in body
        assert 'max="2"' in body

    def test_the_bar_needs_no_inline_style(self, signed_in, world):
        """Section 12's policy refuses one, so a bar built from a width
        would simply be wrong on screen rather than merely unstyled."""
        checklist_service.add_item(world["task"], "Call them", actor=world["admin"], now=_now())
        db.session.commit()
        assert 'style="' not in page(signed_in(world["maria"]), world["task"].id)

    def test_an_assignee_who_is_not_working_cannot_tick(self, signed_in, world):
        checklist_service.add_item(world["task"], "Call them", actor=world["admin"], now=_now())
        db.session.commit()
        assert "disabled" in _row(
            page(signed_in(world["maria"]), world["task"].id), "checklist__tick"
        )

    def test_the_worker_can_tick(self, signed_in, world):
        checklist_service.add_item(world["task"], "Call them", actor=world["admin"], now=_now())
        db.session.commit()
        start(signed_in, world["maria"], world["task"].id)
        assert "disabled" not in _row(
            page(signed_in(world["maria"]), world["task"].id), "checklist__tick"
        )

    def test_only_an_admin_is_offered_the_add_box(self, signed_in, world):
        assert "data-checklist-form" not in page(signed_in(world["maria"]), world["task"].id)
        assert "data-checklist-form" in page(signed_in(world["admin"]), world["task"].id)


# ---- Files ----------------------------------------------------------------


class TestFiles:
    def test_an_empty_one_says_so(self, signed_in, world):
        assert "No files yet." in page(signed_in(world["maria"]), world["task"].id)

    def test_the_limits_are_written_down(self, signed_in, world):
        start(signed_in, world["maria"], world["task"].id)
        body = page(signed_in(world["maria"]), world["task"].id)
        assert "25 MB each" in body
        assert "20 files" in body

    def test_a_file_links_by_id_and_never_by_its_storage_key(self, signed_in, world):
        start(signed_in, world["maria"], world["task"].id)
        row = attachment_service.add_attachment(
            world["task"],
            filename="quote.pdf",
            stream=io.BytesIO(b"%PDF-1.4\nhello"),
            actor=world["maria"],
            now=_now(),
        )
        db.session.commit()

        body = page(signed_in(world["maria"]), world["task"].id)
        assert f'href="/attachments/{row.id}"' in body
        assert row.storage_key not in body
        assert "quote.pdf" in body

    def test_an_assignee_who_is_not_working_is_not_offered_the_picker(self, signed_in, world):
        assert "data-files-form" not in page(signed_in(world["sam"]), world["task"].id)

    def test_the_worker_is(self, signed_in, world):
        start(signed_in, world["maria"], world["task"].id)
        assert "data-files-form" in page(signed_in(world["maria"]), world["task"].id)


# ---- Comments -------------------------------------------------------------


class TestComments:
    def test_an_empty_one_says_so(self, signed_in, world):
        assert "No comments yet." in page(signed_in(world["maria"]), world["task"].id)

    def test_a_comment_shows_who_wrote_it(self, signed_in, world):
        comment_service.add_comment(
            world["task"], "The PO number is on its way.", actor=world["maria"], now=_now()
        )
        db.session.commit()
        body = page(signed_in(world["sam"]), world["task"].id)
        assert "The PO number is on its way." in body
        assert "Maria Santos" in body

    def test_nobody_edits_another_persons_words(self, signed_in, world):
        comment_service.add_comment(world["task"], "Mine.", actor=world["maria"], now=_now())
        db.session.commit()
        # The admin may delete it, but Edit is not offered (section 3).
        body = page(signed_in(world["admin"]), world["task"].id)
        assert "data-remove-comment" in body
        assert "data-edit-comment" not in body

    def test_your_own_can_be_edited(self, signed_in, world):
        comment_service.add_comment(world["task"], "Mine.", actor=world["maria"], now=_now())
        db.session.commit()
        assert "data-edit-comment" in page(signed_in(world["maria"]), world["task"].id)

    def test_an_assignee_may_comment_while_nobody_is_working(self, signed_in, world):
        assert "data-comment-form" in page(signed_in(world["sam"]), world["task"].id)

    def test_but_not_while_somebody_else_holds_it(self, signed_in, world):
        start(signed_in, world["maria"], world["task"].id)
        body = page(signed_in(world["sam"]), world["task"].id)
        assert "data-comment-form" not in body
        # And is told why, rather than left looking at a gap (assumption A2).
        assert "once nobody is working on it" in body

    def test_the_worker_may(self, signed_in, world):
        start(signed_in, world["maria"], world["task"].id)
        assert "data-comment-form" in page(signed_in(world["maria"]), world["task"].id)

    def test_a_comment_is_text_and_never_markup(self, signed_in, world):
        comment_service.add_comment(
            world["task"], "<script>alert(1)</script>", actor=world["maria"], now=_now()
        )
        db.session.commit()
        body = page(signed_in(world["maria"]), world["task"].id)
        assert "<script>alert(1)</script>" not in body
        assert "&lt;script&gt;" in body


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _row(body: str, marker: str) -> str:
    """The one line of markup holding `marker`, so a nearby attribute on a
    different element cannot answer for it."""
    start = body.index(marker)
    return body[body.rindex("<", 0, start) : body.index(">", start) + 1]
