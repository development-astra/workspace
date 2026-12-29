"""Checklist items (specification sections 3, 6 and 7.4).

Section 3 splits this in two, and that split is what these check:

| Tick a checklist item | Admin: yes | Working: yes | Not working: no | Not assigned: no |

and adding or removing the items themselves is editing the task, which the
same table gives the admin alone.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from app.services import checklist as checklist_service
from tests.factories import make_admin, make_board, make_member, make_task


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
    stranger = make_member(name="Stranger", email="stranger@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "stranger": stranger,
        "board": board,
        "task": task,
    }


def add(client, task_id: int, text: str):
    return client.post(f"/api/tasks/{task_id}/checklist", json={"text": text})


def first_item_id(client, task_id: int) -> int:
    body = client.get(f"/api/tasks/{task_id}/checklist").get_json()
    return body["checklist"][0]["id"]


class TestWhoMayChangeTheList:
    def test_an_admin_adds_items(self, signed_in, world):
        client = signed_in(world["admin"])
        response = add(client, world["task"].id, "Ring reception")
        assert response.status_code == 200
        assert response.get_json()["checklist"][0]["text"] == "Ring reception"

    def test_a_member_cannot_add_items(self, signed_in, world):
        """Section 7.5 puts the checklist on the admin's form."""
        response = add(signed_in(world["maria"]), world["task"].id, "Ring reception")
        assert response.status_code == 409
        assert "admin" in response.get_json()["error"]["message"]

    def test_a_member_who_is_working_still_cannot_add_items(self, signed_in, world):
        client = signed_in(world["maria"])
        client.post(f"/api/tasks/{world['task'].id}/start", json={})
        assert add(client, world["task"].id, "Ring reception").status_code == 409

    def test_somebody_not_assigned_gets_a_404(self, signed_in, world):
        response = add(signed_in(world["stranger"]), world["task"].id, "Ring reception")
        assert response.status_code == 404

    def test_an_admin_renames_and_removes(self, signed_in, world):
        client = signed_in(world["admin"])
        add(client, world["task"].id, "Ring reception")
        item_id = first_item_id(client, world["task"].id)

        renamed = client.patch(f"/api/checklist/{item_id}", json={"text": "Ring Dana"})
        assert renamed.get_json()["checklist"][0]["text"] == "Ring Dana"

        removed = client.delete(f"/api/checklist/{item_id}")
        assert removed.get_json()["checklist"] == []


class TestWhoMayTick:
    def test_the_worker_ticks(self, signed_in, world):
        task = world["task"]
        add(signed_in(world["admin"]), task.id, "Ring reception")
        item_id = first_item_id(signed_in(world["admin"]), task.id)

        maria = signed_in(world["maria"])
        maria.post(f"/api/tasks/{task.id}/start", json={})
        response = maria.patch(f"/api/checklist/{item_id}", json={"done": True})

        assert response.status_code == 200
        body = response.get_json()
        assert body["checklist"][0]["done"] is True
        assert body["progress"] == {"done": 1, "total": 1}

    def test_an_assignee_who_is_not_working_cannot_tick(self, signed_in, world):
        """Section 3: that column is a plain no, lock or no lock."""
        task = world["task"]
        add(signed_in(world["admin"]), task.id, "Ring reception")
        item_id = first_item_id(signed_in(world["admin"]), task.id)

        response = signed_in(world["sam"]).patch(f"/api/checklist/{item_id}", json={"done": True})
        assert response.status_code == 409
        assert "Start it first" in response.get_json()["error"]["message"]

    def test_the_other_assignee_cannot_tick_while_somebody_works(self, signed_in, world):
        task = world["task"]
        add(signed_in(world["admin"]), task.id, "Ring reception")
        item_id = first_item_id(signed_in(world["admin"]), task.id)
        signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={})

        response = signed_in(world["sam"]).patch(f"/api/checklist/{item_id}", json={"done": True})
        assert response.status_code == 409

    def test_an_admin_ticks(self, signed_in, world):
        task = world["task"]
        client = signed_in(world["admin"])
        add(client, task.id, "Ring reception")
        item_id = first_item_id(client, task.id)

        assert client.patch(f"/api/checklist/{item_id}", json={"done": True}).status_code == 200

    def test_unticking_forgets_who_ticked_it(self, signed_in, world):
        task = world["task"]
        client = signed_in(world["admin"])
        add(client, task.id, "Ring reception")
        item_id = first_item_id(client, task.id)

        client.patch(f"/api/checklist/{item_id}", json={"done": True})
        client.patch(f"/api/checklist/{item_id}", json={"done": False})

        db.session.expire_all()
        from app.models import ChecklistItem

        item = db.session.get(ChecklistItem, item_id)
        assert item.is_done is False
        assert item.done_by_id is None
        assert item.done_at is None


class TestTheListItself:
    def test_items_keep_the_order_they_were_added_in(self, signed_in, world):
        client = signed_in(world["admin"])
        for text in ("One", "Two", "Three"):
            add(client, world["task"].id, text)

        body = client.get(f"/api/tasks/{world['task'].id}/checklist").get_json()
        assert [item["text"] for item in body["checklist"]] == ["One", "Two", "Three"]

    def test_an_item_can_be_moved_to_the_top(self, signed_in, world):
        client = signed_in(world["admin"])
        for text in ("One", "Two", "Three"):
            add(client, world["task"].id, text)
        items = client.get(f"/api/tasks/{world['task'].id}/checklist").get_json()["checklist"]

        moved = client.patch(f"/api/checklist/{items[2]['id']}", json={"after_id": None})
        assert [item["text"] for item in moved.get_json()["checklist"]] == [
            "Three",
            "One",
            "Two",
        ]

    def test_empty_text_is_refused(self, signed_in, world):
        response = add(signed_in(world["admin"]), world["task"].id, "   ")
        assert response.status_code == 400

    def test_a_very_long_item_is_refused(self, signed_in, world):
        response = add(signed_in(world["admin"]), world["task"].id, "x" * 301)
        assert response.status_code == 400

    def test_there_is_a_limit_on_how_many(self, world):
        """Nothing in section 5 caps this, so the service does."""
        task, admin = world["task"], world["admin"]
        for number in range(checklist_service.ITEMS_MAX):
            checklist_service.add_item(task, f"Item {number}", actor=admin, now=_now())
        db.session.commit()

        with pytest.raises(checklist_service.ChecklistError):
            checklist_service.add_item(task, "One too many", actor=admin, now=_now())

    def test_the_progress_is_what_a_card_shows(self, signed_in, world):
        task = world["task"]
        client = signed_in(world["admin"])
        for text in ("One", "Two", "Three"):
            add(client, task.id, text)
        items = client.get(f"/api/tasks/{task.id}/checklist").get_json()["checklist"]
        client.patch(f"/api/checklist/{items[0]['id']}", json={"done": True})

        assert checklist_service.progress(task.id) == (1, 3)

    def test_a_change_marks_the_task_as_changed(self, signed_in, world):
        """Section 9: the card shows progress, so /api/updates must see it."""
        task = world["task"]
        before = task.updated_at
        add(signed_in(world["admin"]), task.id, "Ring reception")

        db.session.expire_all()
        assert task.updated_at > before


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)
