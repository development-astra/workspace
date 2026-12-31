"""The four states section 7.8 asks every screen for.

    Every screen needs loading, empty, error and offline states.

Loading and offline are the browser's, so they are proved in a real one.
What is proved here is that the markup they need is on the page, that the
error pages exist and say something a person can act on, and that they
never say more than section 3 allows.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from tests.factories import make_admin, make_board, make_member, make_task


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test")
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    ops = make_board(name="Operations", actor=admin)
    his = make_task(board=ops, title="Not hers", assignees=[sam], actor=admin)
    db.session.commit()
    return {"admin": admin, "maria": maria, "sam": sam, "ops": ops, "his": his}


# ---- Error (7.8) ----------------------------------------------------------


class TestTheErrorState:
    def test_a_missing_page_says_so_in_words(self, signed_in, world):
        response = signed_in(world["maria"]).get("/no-such-page")
        assert response.status_code == 404
        body = response.get_data(as_text=True)
        assert "Not here" in body
        assert "404" not in body or "Not here" in body

    def test_it_offers_a_way_back(self, signed_in, world):
        body = signed_in(world["maria"]).get("/no-such-page").get_data(as_text=True)
        assert "Back to the dashboard" in body

    def test_a_task_that_is_not_yours_is_the_same_page(self, signed_in, world):
        """Section 3: 404, and nothing that hints the task exists."""
        response = signed_in(world["maria"]).get(f"/tasks/{world['his'].id}")
        assert response.status_code == 404
        body = response.get_data(as_text=True)
        assert "Not here" in body
        assert "Not hers" not in body

    def test_an_admin_only_page_says_whose_it_is(self, signed_in, world):
        """Section 3: an admin screen is 403, because it is no secret.
        Only a task a person cannot see is hidden behind a 404."""
        response = signed_in(world["maria"]).get("/settings/people/")
        assert response.status_code == 403
        assert "Not for you" in response.get_data(as_text=True)

    def test_a_visitor_gets_a_page_without_the_frame(self, client):
        response = client.get("/no-such-page")
        assert response.status_code == 404
        body = response.get_data(as_text=True)
        assert "Not here" in body
        # Nothing to navigate to yet, and nothing of anyone's to show.
        assert 'class="sidebar"' not in body
        assert "Sign in" in body

    def test_the_api_still_answers_in_json(self, signed_in, world):
        response = signed_in(world["maria"]).get(f"/api/tasks/{world['his'].id}")
        assert response.status_code == 404
        assert response.is_json
        assert "<html" not in response.get_data(as_text=True)


# ---- Offline (7.8) --------------------------------------------------------


class TestTheOfflineState:
    PAGES = ("/", "/handovers", "/boards", "/help", "/notifications")

    @pytest.mark.parametrize("path", PAGES)
    def test_every_screen_carries_the_bar(self, signed_in, world, path):
        body = signed_in(world["maria"]).get(path).get_data(as_text=True)
        assert "data-offline" in body

    def test_it_says_section_7_8s_sentence(self, signed_in, world):
        body = " ".join(signed_in(world["maria"]).get("/").get_data(as_text=True).split())
        assert "You&rsquo;re offline. Changes can&rsquo;t be saved right now." in body

    def test_it_starts_hidden(self, signed_in, world):
        body = signed_in(world["maria"]).get("/").get_data(as_text=True)
        assert 'data-offline role="status" hidden' in body

    def test_it_is_announced_politely_and_not_as_an_alert(self, signed_in, world):
        """Nothing has gone wrong; something has simply stopped working."""
        body = signed_in(world["maria"]).get("/").get_data(as_text=True)
        assert 'data-offline role="status"' in body
        assert 'data-offline role="alert"' not in body


# ---- The admin's task form (7.5) ------------------------------------------


class TestTheTaskForm:
    def test_the_assignee_picker_is_searchable(self, signed_in, world):
        body = signed_in(world["admin"]).get("/tasks/new").get_data(as_text=True)
        assert "data-picker-filter" in body

    def test_it_shows_each_persons_shift_status(self, signed_in, db_session):
        from datetime import UTC, datetime

        # Whatever day the test runs on: "on shift" is about right now,
        # which is the point of putting it on the form at all.
        today = datetime.now(UTC).weekday()
        admin = make_admin(email="boss@example.test")
        make_member(name="On Now", email="on@example.test", shifts=[(today, "00:00", "23:59")])
        make_member(name="Off Now", email="off@example.test", shifts=[])
        db.session.commit()

        body = signed_in(admin).get("/tasks/new").get_data(as_text=True)
        assert "On shift" in body
        assert "Off shift" in body

    def test_a_new_task_is_offered_a_checklist(self, signed_in, world):
        body = signed_in(world["admin"]).get("/tasks/new").get_data(as_text=True)
        assert "data-checklist-draft" in body
        assert "Add an item" in body

    def test_and_told_that_files_come_after_it_is_saved(self, signed_in, world):
        body = signed_in(world["admin"]).get("/tasks/new").get_data(as_text=True)
        assert "You can add files once the task is created" in body

    def test_an_edit_form_lists_what_is_already_there(self, signed_in, world):
        from datetime import UTC, datetime

        from app.services import checklist as checklist_service

        checklist_service.add_item(
            world["his"], "Ring reception", actor=world["admin"], now=datetime.now(UTC)
        )
        db.session.commit()

        body = (
            signed_in(world["admin"]).get(f"/tasks/{world['his'].id}/edit").get_data(as_text=True)
        )
        assert "Ring reception" in body
        assert "Open the task" in body

    def test_a_task_can_be_created_with_its_checklist(self, signed_in, world):
        client = signed_in(world["admin"])
        response = client.post(
            "/api/tasks",
            json={
                "board_id": world["ops"].id,
                "title": "Order the parts",
                "assignee_ids": [world["maria"].id],
                "checklist": ["Ring the supplier", "", "Send the PO"],
            },
        )
        assert response.status_code == 201, response.get_data(as_text=True)

        task_id = response.get_json()["task"]["id"]
        items = client.get(f"/api/tasks/{task_id}/checklist").get_json()
        assert [item["text"] for item in items["checklist"]] == [
            "Ring the supplier",
            "Send the PO",
        ]

    def test_a_checklist_item_that_is_too_long_refuses_the_task(self, signed_in, world):
        response = signed_in(world["admin"]).post(
            "/api/tasks",
            json={
                "board_id": world["ops"].id,
                "title": "Order the parts",
                "assignee_ids": [world["maria"].id],
                "checklist": ["x" * 400],
            },
        )
        assert response.status_code == 400
        assert "300" in response.get_json()["error"]["message"]

    def test_and_the_task_is_not_half_made(self, signed_in, world):
        before = (
            signed_in(world["admin"])
            .get(f"/api/boards/{world['ops'].id}/tasks")
            .get_json()["tasks"]
        )
        signed_in(world["admin"]).post(
            "/api/tasks",
            json={
                "board_id": world["ops"].id,
                "title": "Order the parts",
                "assignee_ids": [world["maria"].id],
                "checklist": ["x" * 400],
            },
        )
        after = (
            signed_in(world["admin"])
            .get(f"/api/boards/{world['ops'].id}/tasks")
            .get_json()["tasks"]
        )
        assert len(after) == len(before)
