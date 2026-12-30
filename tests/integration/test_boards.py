"""Boards and labels (specification sections 6 and 8.3)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.models import Board, Label, LabelColor, TaskStatus
from app.services import boards as board_service
from tests.factories import make_admin, make_board, make_label, make_member, make_task

NOW = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


@pytest.fixture()
def people(db_session):
    admin = make_admin(email="admin@example.test")
    maria = make_member(name="Maria", email="maria@example.test")
    db.session.commit()
    return admin, maria


def test_board_names_are_unique_whatever_the_case(people):
    admin, _member = people
    board_service.create_board(name="Operations", description=None, actor=admin)
    db.session.commit()

    with pytest.raises(board_service.BoardError):
        board_service.create_board(name="  operations ", description=None, actor=admin)


def test_a_board_needs_a_name(people):
    admin, _member = people
    with pytest.raises(board_service.BoardError):
        board_service.create_board(name="   ", description=None, actor=admin)


def test_a_board_with_unfinished_work_cannot_be_archived(people):
    admin, maria = people
    board = make_board(name="Operations")
    make_task(board=board, assignees=[maria], actor=admin)
    db.session.commit()

    with pytest.raises(board_service.BoardError):
        board_service.archive_board(board, now=NOW)


def test_a_board_can_be_archived_once_the_work_is_done(people, db_session):
    admin, maria = people
    board = make_board(name="Operations")
    make_task(board=board, assignees=[maria], actor=admin, status=TaskStatus.DONE.value)
    db.session.commit()

    board_service.archive_board(board, now=NOW)
    db.session.commit()
    assert board.archived_at == NOW

    board_service.restore_board(board)
    db.session.commit()
    assert board.archived_at is None


def test_the_counts_are_one_per_column(people):
    admin, maria = people
    board = make_board(name="Operations")
    make_task(board=board, title="A", assignees=[maria], actor=admin)
    make_task(board=board, title="B", assignees=[maria], actor=admin)
    make_task(board=board, title="C", assignees=[maria], actor=admin, status=TaskStatus.DONE.value)
    db.session.commit()

    counts = board_service.task_counts(board.id)
    assert counts["todo"] == 2
    assert counts["done"] == 1
    assert counts["in_progress"] == 0
    assert counts["waiting"] == 0


def test_there_are_exactly_the_eight_label_colours(people):
    """Section 8.3 fixes the palette so every label stays readable."""
    assert len(board_service.LABEL_COLORS) == 8
    assert set(board_service.LABEL_COLORS) == {colour.value for colour in LabelColor}


def test_a_label_colour_must_be_one_of_them(people):
    with pytest.raises(board_service.BoardError):
        board_service.create_label(name="Billing", color="hotpink")


def test_label_names_are_unique_whatever_the_case(people):
    board_service.create_label(name="Billing", color="blue")
    db.session.commit()
    with pytest.raises(board_service.BoardError):
        board_service.create_label(name="billing", color="green")


def test_deleting_a_label_leaves_its_tasks_alone(people):
    admin, maria = people
    board = make_board(name="Operations")
    label = make_label(name="Billing", color="blue")
    task = make_task(board=board, assignees=[maria], actor=admin, labels=[label])
    db.session.commit()

    board_service.delete_label(label)
    db.session.commit()
    db.session.refresh(task)

    assert task.id is not None
    assert task.labels == []
    assert db.session.get(Label, label.id) is None


def test_an_admin_can_run_the_whole_board_screen(signed_in, people):
    admin, _member = people
    client = signed_in(admin)

    created = client.post("/boards/new", data={"name": "Operations", "description": "Day to day"})
    assert created.status_code == 302
    board = db.session.scalar(db.select(Board).where(Board.name == "Operations"))

    assert client.get(f"/boards/{board.id}").status_code == 200
    assert client.get(f"/boards/{board.id}/edit").status_code == 200

    renamed = client.post(f"/boards/{board.id}/edit", data={"name": "Ops", "description": ""})
    assert renamed.status_code == 302
    db.session.expire_all()
    assert db.session.get(Board, board.id).name == "Ops"


def test_a_duplicate_name_comes_back_with_the_reason(signed_in, people):
    admin, _member = people
    make_board(name="Operations")
    db.session.commit()

    client = signed_in(admin)
    response = client.post("/boards/new", data={"name": "Operations", "description": ""})
    assert response.status_code == 400
    assert "already" in response.get_data(as_text=True).lower()


def test_the_label_screen_adds_and_removes(signed_in, people):
    admin, _member = people
    client = signed_in(admin)

    assert client.get("/settings/labels").status_code == 200

    added = client.post(
        "/settings/labels", data={"action": "create", "name": "Billing", "color": "blue"}
    )
    assert added.status_code == 302
    label = db.session.scalar(db.select(Label).where(Label.name == "Billing"))
    assert label is not None

    body = client.get("/settings/labels").get_data(as_text=True)
    assert "Billing" in body
    assert "label-chip--blue" in body

    removed = client.post("/settings/labels", data={"action": "delete", "label_id": label.id})
    assert removed.status_code == 302
    db.session.expire_all()
    assert db.session.get(Label, label.id) is None


def test_a_bad_colour_is_explained_not_crashed(signed_in, people):
    admin, _member = people
    client = signed_in(admin)
    response = client.post(
        "/settings/labels", data={"action": "create", "name": "Billing", "color": "hotpink"}
    )
    assert response.status_code == 200
    assert "colour" in response.get_data(as_text=True).lower()


def test_the_task_form_renders_for_an_admin(signed_in, people):
    admin, _member = people
    board = make_board(name="Operations")
    make_label(name="Billing", color="blue")
    db.session.commit()

    client = signed_in(admin)
    body = client.get("/tasks/new", query_string={"board": board.id}).get_data(as_text=True)
    assert "Operations" in body
    assert "Billing" in body
    assert "Maria" in body
    # Assumption A1: an admin is not offered as somebody to assign. Their
    # own name is in the profile menu, so look at the picker, not the page.
    start = body.index("data-picker>")
    picker = body[start : body.index("</fieldset>", start)]
    assert "Maria" in picker
    assert "Admin Person" not in picker
