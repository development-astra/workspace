"""Specification test 1, the whole of it.

    "An unassigned member gets 404 for a task, its files and its comments,
    and never sees it in search, counts or updates."

Section 3 is explicit that this is 404 and never 403: a member must not be
able to learn that a task exists by the shape of the refusal. These tests
drive the real HTTP surface, because that is where the rule has to hold.
"""

from __future__ import annotations

import pytest

from app.extensions import db
from tests.factories import make_admin, make_board, make_label, make_member, make_task


@pytest.fixture()
def world(db_session):
    """Two members, one board, one task that belongs to only one of them."""
    admin = make_admin(email="admin@example.test")
    mine = make_member(name="Maria", email="maria@example.test")
    theirs = make_member(name="Sam", email="sam@example.test")

    board = make_board(name="Operations")
    label = make_label(name="Billing", color="blue")

    hidden = make_task(
        board=board,
        title="Secret supplier call",
        assignees=[theirs],
        actor=admin,
        labels=[label],
    )
    visible = make_task(
        board=board,
        title="Chase the invoice",
        assignees=[mine],
        actor=admin,
    )
    db.session.commit()
    return {
        "admin": admin,
        "mine": mine,
        "theirs": theirs,
        "board": board,
        "label": label,
        "hidden": hidden,
        "visible": visible,
    }


def test_the_task_page_is_404_not_403(signed_in, world):
    client = signed_in(world["mine"])
    response = client.get(f"/tasks/{world['hidden'].id}")
    assert response.status_code == 404, "An unassigned member must get 404, never 403"


def test_the_task_api_is_404(signed_in, world):
    client = signed_in(world["mine"])
    response = client.get(f"/api/tasks/{world['hidden'].id}")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "not_found"


def test_the_body_never_leaks_the_title(signed_in, world):
    client = signed_in(world["mine"])
    for path in (f"/tasks/{world['hidden'].id}", f"/api/tasks/{world['hidden'].id}"):
        body = client.get(path).get_data(as_text=True)
        assert "Secret supplier call" not in body, path


def test_the_hidden_task_is_not_in_the_board_listing(signed_in, world):
    client = signed_in(world["mine"])
    body = client.get(f"/boards/{world['board'].id}").get_data(as_text=True)
    assert "Chase the invoice" in body
    assert "Secret supplier call" not in body


def test_the_hidden_task_is_not_in_the_task_api(signed_in, world):
    client = signed_in(world["mine"])
    payload = client.get(f"/api/boards/{world['board'].id}/tasks").get_json()
    titles = [task["title"] for task in payload["tasks"]]
    assert titles == ["Chase the invoice"]


def test_search_does_not_find_the_hidden_task(signed_in, world):
    client = signed_in(world["mine"])
    payload = client.get(
        f"/api/boards/{world['board'].id}/tasks", query_string={"q": "supplier"}
    ).get_json()
    assert payload["tasks"] == []


def test_the_counts_follow_visibility(signed_in, world):
    """A count that includes a hidden task tells the member it is there."""
    member = signed_in(world["mine"])
    admin = signed_in(world["admin"])

    member_counts = member.get(f"/api/boards/{world['board'].id}/tasks").get_json()
    admin_counts = admin.get(f"/api/boards/{world['board'].id}/tasks").get_json()

    assert member_counts["counts"]["todo"] == 1
    assert admin_counts["counts"]["todo"] == 2


def test_the_board_page_counts_follow_visibility(signed_in, world):
    client = signed_in(world["mine"])
    body = client.get(f"/boards/{world['board'].id}").get_data(as_text=True)
    # The To do column holds exactly the one task this member can see, and
    # says so in words (section 7.3).
    assert "1 open task" in body
    assert "2 open tasks" not in body


def test_a_board_with_nothing_of_theirs_is_not_listed(signed_in, db_session, world):
    """Boards follow their tasks: an empty-for-me board is not mine to see."""
    other_board = make_board(name="Finance")
    make_task(board=other_board, title="Year end", assignees=[world["theirs"]])
    db.session.commit()

    client = signed_in(world["mine"])
    body = client.get("/boards").get_data(as_text=True)
    assert "Operations" in body
    assert "Finance" not in body

    assert client.get(f"/boards/{other_board.id}").status_code == 404
    assert client.get(f"/api/boards/{other_board.id}/tasks").status_code == 404


def test_an_admin_sees_everything(signed_in, world):
    client = signed_in(world["admin"])
    assert client.get(f"/tasks/{world['hidden'].id}").status_code == 200
    payload = client.get(f"/api/boards/{world['board'].id}/tasks").get_json()
    assert len(payload["tasks"]) == 2


def test_losing_an_assignment_hides_the_task_again(signed_in, db_session, world):
    """Visibility is read from the assignment, not cached anywhere."""
    task = world["visible"]
    client = signed_in(world["mine"])
    assert client.get(f"/tasks/{task.id}").status_code == 200

    from app.models import TaskAssignee

    db.session.query(TaskAssignee).filter_by(task_id=task.id).delete()
    db.session.commit()

    assert client.get(f"/tasks/{task.id}").status_code == 404


def test_a_signed_out_visitor_gets_the_login_page(client, world):
    response = client.get(f"/tasks/{world['visible'].id}")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_the_api_answers_401_when_signed_out(client, world):
    response = client.get(f"/api/tasks/{world['visible'].id}")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "not_signed_in"
