"""Specification test 2, the whole of it.

    "A member cannot create, edit, assign or archive a task through the API."

Section 3 gives admins the task management and members the work. The refusal
for an admin-only action is 403, because the member already knows the task is
there; 404 is reserved for a task they cannot see at all.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from tests.factories import make_admin, make_board, make_label, make_member, make_task


@pytest.fixture()
def world(db_session):
    admin = make_admin(email="admin@example.test")
    mine = make_member(name="Maria", email="maria@example.test")
    other = make_member(name="Sam", email="sam@example.test")
    board = make_board(name="Operations")
    label = make_label(name="Billing", color="blue")
    task = make_task(board=board, title="Chase the invoice", assignees=[mine], actor=admin)
    hidden = make_task(board=board, title="Hidden", assignees=[other], actor=admin)
    db.session.commit()
    return {
        "admin": admin,
        "mine": mine,
        "other": other,
        "board": board,
        "label": label,
        "task": task,
        "hidden": hidden,
    }


@pytest.fixture()
def member(signed_in, world):
    return signed_in(world["mine"])


def _forbidden(response) -> None:
    assert response.status_code == 403, response.get_data(as_text=True)
    assert response.get_json()["error"]["code"] == "forbidden"


def test_a_member_cannot_create_a_task(member, world):
    _forbidden(
        member.post(
            "/api/tasks",
            json={
                "board_id": world["board"].id,
                "title": "Mine now",
                "assignee_ids": [world["mine"].id],
            },
        )
    )


def test_a_member_cannot_edit_a_task_they_are_assigned(member, world):
    _forbidden(
        member.patch(
            f"/api/tasks/{world['task'].id}",
            json={"title": "Renamed", "version": world["task"].version},
        )
    )


def test_a_member_cannot_assign_a_task(member, world):
    _forbidden(
        member.put(
            f"/api/tasks/{world['task'].id}/assignees",
            json={"assignee_ids": [world["mine"].id], "version": world["task"].version},
        )
    )


def test_a_member_cannot_archive_or_restore_a_task(member, world):
    _forbidden(member.post(f"/api/tasks/{world['task'].id}/archive", json={}))
    _forbidden(member.post(f"/api/tasks/{world['task'].id}/restore", json={}))


def test_a_member_cannot_see_the_member_list(member):
    _forbidden(member.get("/api/members"))


def test_an_admin_only_route_refuses_before_it_looks(member, world):
    """A member gets the same 403 whether or not the task is theirs.

    Checking the role first means the refusal cannot be used to probe which
    tasks exist; the visibility rule in section 3 never has to come into it.
    Decision D24.
    """
    hidden, mine = world["hidden"].id, world["task"].id
    for task_id in (hidden, mine):
        _forbidden(member.patch(f"/api/tasks/{task_id}", json={"title": "x", "version": 1}))
        _forbidden(member.post(f"/api/tasks/{task_id}/archive", json={}))
    _forbidden(member.patch("/api/tasks/999999", json={"title": "x", "version": 1}))


def test_nothing_changed_in_the_database(member, world):
    member.patch(
        f"/api/tasks/{world['task'].id}",
        json={"title": "Renamed", "version": world["task"].version},
    )
    member.post(f"/api/tasks/{world['task'].id}/archive", json={})
    db.session.expire_all()

    from app.models import Task

    task = db.session.get(Task, world["task"].id)
    assert task.title == "Chase the invoice"
    assert task.archived_at is None
    assert task.version == 1


def test_the_admin_pages_refuse_a_member(member, world):
    board_id = world["board"].id
    for path in ("/boards/new", f"/boards/{board_id}/edit", "/tasks/new", "/settings/labels"):
        assert member.get(path).status_code == 403, path
    assert member.post(f"/boards/{board_id}/archive").status_code == 403


def test_an_admin_can_do_all_of_it(signed_in, world):
    client = signed_in(world["admin"])

    created = client.post(
        "/api/tasks",
        json={
            "board_id": world["board"].id,
            "title": "Mine now",
            "assignee_ids": [world["mine"].id],
            "label_ids": [world["label"].id],
        },
    )
    assert created.status_code == 201, created.get_data(as_text=True)
    task = created.get_json()["task"]
    assert task["status"] == "todo"
    assert [person["id"] for person in task["assignees"]] == [world["mine"].id]

    edited = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": "Renamed", "priority": "high", "version": task["version"]},
    )
    assert edited.status_code == 200, edited.get_data(as_text=True)
    assert edited.get_json()["task"]["title"] == "Renamed"

    assigned = client.put(
        f"/api/tasks/{task['id']}/assignees",
        json={
            "assignee_ids": [world["mine"].id, world["other"].id],
            "version": edited.get_json()["task"]["version"],
        },
    )
    assert assigned.status_code == 200, assigned.get_data(as_text=True)
    assert len(assigned.get_json()["task"]["assignees"]) == 2

    archived = client.post(f"/api/tasks/{task['id']}/archive", json={})
    assert archived.status_code == 200
    assert archived.get_json()["task"]["archived"] is True


def test_a_stale_version_is_409_and_returns_the_current_task(signed_in, world):
    """Section 6: nothing is overwritten silently."""
    client = signed_in(world["admin"])
    task_id = world["task"].id

    first = client.patch(f"/api/tasks/{task_id}", json={"title": "First", "version": 1})
    assert first.status_code == 200

    second = client.patch(f"/api/tasks/{task_id}", json={"title": "Second", "version": 1})
    assert second.status_code == 409
    body = second.get_json()["error"]
    assert body["code"] == "stale_version"
    assert body["task"]["title"] == "First"


def test_an_admin_is_never_an_assignee(signed_in, world):
    """Assumption A1: admins manage the work, they do not take shifts."""
    client = signed_in(world["admin"])
    response = client.post(
        "/api/tasks",
        json={
            "board_id": world["board"].id,
            "title": "Not for an admin",
            "assignee_ids": [world["admin"].id],
        },
    )
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "bad_request"


def test_an_inactive_person_cannot_be_assigned(signed_in, db_session, world):
    gone = make_member(name="Gone", email="gone@example.test", is_active=False)
    db.session.commit()

    client = signed_in(world["admin"])
    response = client.post(
        "/api/tasks",
        json={
            "board_id": world["board"].id,
            "title": "Nobody home",
            "assignee_ids": [gone.id],
        },
    )
    assert response.status_code == 400
