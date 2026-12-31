"""Board, List and Grid, and the task panel (specification sections 7.3 and 7.4).

Three things are worth proving on the server rather than in the browser:
the view a person last chose comes back to them, a paused task is findable
in the Handover column, and the panel is the same task as the full page so
the two cannot drift apart.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.models import BoardView, TaskStatus
from app.services import boards as board_service
from app.services import handover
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


def flat(text: str) -> str:
    """One space between words, so a test is about the words not the wrapping."""
    return re.sub(r"\s+", " ", text)


def board_page(client, board_id: int, query: str = "") -> str:
    response = client.get(f"/boards/{board_id}{query}")
    assert response.status_code == 200
    return response.get_data(as_text=True)


# ---- The view buttons (section 7.3) --------------------------------------


class TestRememberingTheView:
    def test_a_new_person_starts_on_the_board(self, world):
        assert world["maria"].board_view == BoardView.BOARD.value

    def test_the_choice_is_remembered_for_next_time(self, signed_in, world):
        client = signed_in(world["maria"])
        board_id = world["board"].id

        response = client.post(f"/boards/{board_id}/view", data={"view": "grid"})
        assert response.status_code == 302

        db.session.expire_all()
        assert world["maria"].board_view == BoardView.GRID.value

        # And the board comes back as a grid without being asked again.
        assert 'class="card-grid"' in board_page(client, board_id)

    def test_each_person_has_their_own_choice(self, signed_in, world):
        signed_in(world["maria"]).post(f"/boards/{world['board'].id}/view", data={"view": "list"})
        db.session.expire_all()
        assert world["maria"].board_view == BoardView.LIST.value
        assert world["sam"].board_view == BoardView.BOARD.value

    def test_a_name_we_do_not_know_leaves_the_choice_alone(self, signed_in, world):
        client = signed_in(world["maria"])
        board_id = world["board"].id
        client.post(f"/boards/{board_id}/view", data={"view": "list"})
        client.post(f"/boards/{board_id}/view", data={"view": "calendar"})

        db.session.expire_all()
        assert world["maria"].board_view == BoardView.LIST.value

    def test_a_view_in_the_address_is_shown_but_not_remembered(self, signed_in, world):
        """A shared link may show a grid without changing what I usually see."""
        client = signed_in(world["maria"])
        board_id = world["board"].id

        assert 'class="card-grid"' in board_page(client, board_id, "?view=grid")
        db.session.expire_all()
        assert world["maria"].board_view == BoardView.BOARD.value

    def test_the_control_marks_the_current_view_in_words(self, signed_in, world):
        """Section 8.6: never by colour alone."""
        page = board_page(signed_in(world["maria"]), world["board"].id, "?view=list")
        assert 'value="list"' in page
        assert 'aria-current="true"' in page

    def test_somebody_elses_board_is_still_a_404(self, signed_in, world):
        response = signed_in(world["stranger"]).post(
            f"/boards/{world['board'].id}/view", data={"view": "list"}
        )
        assert response.status_code == 404

    def test_the_three_views_are_the_only_ones(self):
        # The order a person reads them in comes from docs/BOARD_DESIGN.md.
        assert board_service.VIEW_NAMES == ("board", "list", "grid")

    def test_the_kanban_view_is_still_stored_as_board(self):
        """Renaming what a person reads is not a reason to migrate a column."""
        assert dict(board_service.VIEWS)["board"] == "Kanban"
        assert BoardView.BOARD.value == "board"


class TestWhatEachViewShows:
    def test_the_list_names_the_columns_section_7_3_asks_for(self, signed_in, world):
        page = board_page(signed_in(world["maria"]), world["board"].id, "?view=list")
        for heading in ("Task", "Status", "Assignees", "Priority", "Due", "Working now"):
            assert f">{heading}<" in page

    def test_the_list_marks_a_status_with_its_column_dot(self, signed_in, world):
        """Section 7.3 gives each column a colour. Four identical grey
        pills in a list told a reader nothing, so the pill carries the
        column's own dot."""
        page = board_page(signed_in(world["maria"]), world["board"].id, "?view=list")
        assert "status-pill--todo" in page
        assert "status-pill__dot" in page

    def test_every_cell_in_the_list_carries_its_own_heading(self, signed_in, world):
        """On a phone the heading row goes and each row becomes a card, so
        a cell with no label of its own is a value with no name."""
        page = board_page(signed_in(world["maria"]), world["board"].id, "?view=list")
        for label in ("Status", "Assignees", "Priority", "Due", "Working now"):
            assert f'data-label="{label}"' in page

    def test_the_list_says_who_is_working_on_it(self, signed_in, world):
        maria = world["maria"]
        client = signed_in(maria)
        client.post(f"/api/tasks/{world['task'].id}/start", json={})

        page = board_page(client, world["board"].id, "?view=list")
        assert "Maria Santos" in page

    def test_the_grid_shows_the_same_cards(self, signed_in, world):
        page = board_page(signed_in(world["maria"]), world["board"].id, "?view=grid")
        assert "card-grid" in page
        assert "Chase the invoice" in page

    def test_a_card_carries_its_checklist_files_and_comments(self, signed_in, world):
        """Section 7.3 lists them on the card; step 8 fills them in."""
        from app.models import ChecklistItem

        task = world["task"]
        db.session.add(ChecklistItem(task_id=task.id, text="Ring them", is_done=True))
        db.session.add(ChecklistItem(task_id=task.id, text="Send the order", is_done=False))
        db.session.commit()

        page = board_page(signed_in(world["maria"]), world["board"].id)
        assert "1/2" in page


class TestThePausedColumn:
    def test_a_paused_task_is_found_in_handover(self, signed_in, world):
        """Section 4.1: paused has no column of its own."""
        maria, task = world["maria"], world["task"]
        # Sam off the task, so Maria is the only assignee and stopping pauses it.
        dropped = signed_in(world["admin"]).put(
            f"/api/tasks/{task.id}/assignees",
            json={"assignee_ids": [maria.id], "version": task.version},
        )
        assert dropped.status_code == 200, dropped.get_data(as_text=True)
        client = signed_in(maria)
        client.post(f"/api/tasks/{task.id}/start", json={})
        stopped = client.post(
            f"/api/tasks/{task.id}/handover",
            json={"done": "Rang them twice.", "not_done": "No order number yet."},
        )
        assert stopped.status_code == 200, stopped.get_data(as_text=True)

        db.session.expire_all()
        assert task.status == TaskStatus.PAUSED.value

        page = board_page(client, world["board"].id)
        handover_column = page.split('data-column="waiting"')[1].split("</section>")[0]
        assert "Chase the invoice" in handover_column
        assert "Paused, no other assignee" in handover_column

    def test_the_list_calls_it_handover_and_badges_it_paused(self, signed_in, world):
        """Grouping is by column, never by status, so the status pill says
        the column; "Paused" is the badge beside it, said once."""
        maria, task = world["maria"], world["task"]
        signed_in(world["admin"]).put(
            f"/api/tasks/{task.id}/assignees",
            json={"assignee_ids": [maria.id], "version": task.version},
        )
        client = signed_in(maria)
        client.post(f"/api/tasks/{task.id}/start", json={})
        client.post(
            f"/api/tasks/{task.id}/handover",
            json={"done": "Rang them twice.", "not_done": "No order number yet."},
        )
        db.session.expire_all()
        assert task.status == TaskStatus.PAUSED.value

        page = board_page(client, world["board"].id, "?view=list")
        row = page.split("Chase the invoice")[1].split("</tr>")[0]
        assert "status-pill--waiting" in row
        assert ">Handover<" in row
        assert row.count("Paused") == 1

    def test_the_count_on_the_boards_page_puts_it_in_handover(self, world):
        task = world["task"]
        task.status = TaskStatus.PAUSED.value
        db.session.commit()

        counts = board_service.task_counts(world["board"].id)
        assert counts["waiting"] == 1
        assert "paused" not in counts

    def test_a_status_maps_to_its_own_column_otherwise(self):
        assert board_service.column_of("paused") == "waiting"
        for status in ("todo", "in_progress", "waiting", "done"):
            assert board_service.column_of(status) == status


# ---- The panel (section 7.4) ---------------------------------------------


class TestThePanel:
    def test_the_panel_is_the_same_task_as_the_page(self, signed_in, world):
        client = signed_in(world["maria"])
        task_id = world["task"].id

        panel = client.get(f"/tasks/{task_id}/panel")
        page = client.get(f"/tasks/{task_id}")
        assert panel.status_code == 200
        assert page.status_code == 200

        # The panel is a fragment, not a whole document.
        body = panel.get_data(as_text=True)
        assert "<!DOCTYPE html>" not in body
        assert 'data-task="' in body
        assert "Chase the invoice" in body
        assert "Chase the invoice" in page.get_data(as_text=True)

    def test_the_panel_follows_the_order_in_section_7_4(self, signed_in, world):
        maria = world["maria"]
        client = signed_in(maria)
        task = world["task"]
        task.description = "The invoice from October."
        db.session.commit()

        body = client.get(f"/tasks/{task.id}/panel").get_data(as_text=True)
        # 1 title, status and action, 4 description, 6 comments.
        order = [
            body.index("task-detail__title"),
            body.index("task-detail__tools"),
            body.index("task-detail__description"),
            body.index("data-comments-section"),
        ]
        assert order == sorted(order)

    def test_the_history_is_closed_by_default(self, signed_in, world):
        body = (
            signed_in(world["maria"]).get(f"/tasks/{world['task'].id}/panel").get_data(as_text=True)
        )
        pane = re.search(r"<div[^>]*data-pane=\"history\"[^>]*>", body)
        assert pane is not None
        assert " hidden" in pane.group(0)

    def test_a_task_i_cannot_see_is_a_404(self, signed_in, world):
        response = signed_in(world["stranger"]).get(f"/tasks/{world['task'].id}/panel")
        assert response.status_code == 404

    def test_a_locked_out_assignee_is_told_how_to_get_it_back(self, signed_in, world):
        """Section 7.4 gives the sentence word for word."""
        signed_in(world["maria"]).post(f"/api/tasks/{world['task'].id}/start", json={})

        body = (
            signed_in(world["sam"]).get(f"/tasks/{world['task'].id}/panel").get_data(as_text=True)
        )
        assert (
            "Maria Santos is working on this task. You can start it once it is "
            "handed over." in flat(body)
        )
        assert "data-action=" not in body

    def test_the_worker_keeps_their_buttons(self, signed_in, world):
        client = signed_in(world["maria"])
        client.post(f"/api/tasks/{world['task'].id}/start", json={})

        body = client.get(f"/tasks/{world['task'].id}/panel").get_data(as_text=True)
        assert 'data-action="open-handover"' in body
        assert 'data-action="complete"' in body

    def test_every_drag_is_also_a_button(self, signed_in, world):
        """Section 7.3: "Every drag action MUST also be available as a button"."""
        maria, task = world["maria"], world["task"]
        client = signed_in(maria)

        # To do -> In progress.
        assert 'data-action="start"' in client.get(f"/tasks/{task.id}/panel").get_data(as_text=True)

        client.post(f"/api/tasks/{task.id}/start", json={})
        body = client.get(f"/tasks/{task.id}/panel").get_data(as_text=True)
        # In progress -> Handover, and In progress -> Done.
        assert 'data-action="open-handover"' in body
        assert 'data-action="complete"' in body

        # An admin's drags: release, and reorder (which has no dialog).
        admin_body = signed_in(world["admin"]).get(f"/tasks/{task.id}/panel").get_data(as_text=True)
        assert 'data-action="release"' in admin_body

    def test_the_note_and_its_contact_buttons_travel_with_the_panel(self, signed_in, world):
        """Section 4.8: the system note carries a way to reach the person."""
        maria, sam, task = world["maria"], world["sam"], world["task"]
        client = signed_in(maria)
        client.post(f"/api/tasks/{task.id}/start", json={})

        handover.end_sessions_for_logout(maria.id, now=datetime.now(UTC))
        db.session.commit()

        body = signed_in(sam).get(f"/tasks/{task.id}/panel").get_data(as_text=True)
        assert "No handover note" in body
        assert "mailto:maria@example.test" in body
        assert "wa.me/15550100111" in body


# ---- What a column and a card show (section 7.3) -------------------------


class TestTheColumnHeading:
    """Each column names itself and says how much is in it (section 7.3)."""

    def test_it_counts_in_words_not_just_a_number(self, signed_in, world):
        client = signed_in(world["admin"])
        page = flat(board_page(client, world["board"].id))
        assert "1 open task" in page

    def test_one_is_singular(self, signed_in, world):
        client = signed_in(world["admin"])
        page = flat(board_page(client, world["board"].id))
        assert "1 open tasks" not in page

    def test_an_empty_column_says_nothing_rather_than_zero_tasks(self, signed_in, world):
        client = signed_in(world["admin"])
        page = flat(board_page(client, world["board"].id))
        assert "0 open tasks" not in page

    def test_the_wording_suits_the_column_and_the_count(self):
        """A pure function, so every case can be checked at once."""
        from app.services.boards import column_count_text

        assert column_count_text("todo", 0) == ""
        assert column_count_text("todo", 1) == "1 open task"
        assert column_count_text("todo", 3) == "3 open tasks"
        assert column_count_text("in_progress", 2) == "2 open tasks"
        assert column_count_text("waiting", 2) == "2 open tasks"
        assert column_count_text("done", 1) == "1 completed task"
        assert column_count_text("done", 2) == "2 completed tasks"
        assert column_count_text("done", 0) == ""

    def test_the_colour_dot_is_decorative(self, signed_in, world):
        """Section 8.6: status is never carried by colour alone."""
        client = signed_in(world["admin"])
        page = board_page(client, world["board"].id)
        for dot in re.findall(r'<span class="column__dot[^>]*>', page):
            assert 'aria-hidden="true"' in dot


class TestAddingATaskFromTheColumn:
    """Section 3: only an admin creates tasks, and a task starts in To do."""

    def test_an_admin_can_add_from_the_to_do_column(self, signed_in, world):
        client = signed_in(world["admin"])
        page = board_page(client, world["board"].id)
        assert "column__add" in page

    def test_it_lands_on_the_form_for_this_board(self, signed_in, world):
        client = signed_in(world["admin"])
        page = board_page(client, world["board"].id)
        match = re.search(r'class="[^"]*column__add[^"]*" href="([^"]+)"', page)
        assert match, "the add button is a link to the new task form"
        assert f"board={world['board'].id}" in match.group(1)

    def test_a_member_never_sees_it(self, signed_in, world):
        client = signed_in(world["maria"])
        page = board_page(client, world["board"].id)
        assert "column__add" not in page

    def test_it_is_only_on_the_column_a_task_can_start_in(self, signed_in, world):
        """A task cannot be created straight into In progress or Done."""
        client = signed_in(world["admin"])
        page = board_page(client, world["board"].id)
        assert page.count("column__add") == 1


class TestTheCardFooter:
    def test_the_people_and_the_counts_sit_on_one_row(self, signed_in, world):
        client = signed_in(world["admin"])
        page = board_page(client, world["board"].id)
        assert "task-card__foot" in page

    def test_a_due_date_is_shown_with_its_icon(self, signed_in, world):
        from datetime import date

        world["task"].due_date = date(2027, 3, 4)
        db.session.commit()

        client = signed_in(world["admin"])
        page = flat(board_page(client, world["board"].id))
        assert "Due Date 04 Mar 2027" in page
        # The icon is decorative; the word "Due" carries the meaning.
        assert "task-card__due" in page


# ---- The frame around a board (docs/BOARD_DESIGN.md) ----------------------


def tabs_in(page: str) -> str:
    start = page.index("data-board-tabs")
    return page[start : page.index("</nav>", start)]


class TestTheTabsAndThePeople:
    """Both are drawn from what the reader may already see, and no more."""

    def test_a_member_gets_a_tab_for_their_own_boards_only(self, signed_in, world):
        other = make_board(name="Private work", actor=world["admin"])
        make_task(board=other, title="Not theirs", assignees=[world["stranger"]])
        db.session.commit()

        tabs = tabs_in(board_page(signed_in(world["maria"]), world["board"].id))
        assert "Operations" in tabs
        assert 'aria-current="page"' in tabs
        assert "Private work" not in tabs
        assert "New board" not in tabs

    def test_an_admin_gets_every_board_and_a_way_to_add_one(self, signed_in, world):
        make_board(name="Private work", actor=world["admin"])
        db.session.commit()

        tabs = tabs_in(board_page(signed_in(world["admin"]), world["board"].id))
        assert "Operations" in tabs
        assert "Private work" in tabs
        assert "New board" in tabs

    def test_a_member_sees_only_people_they_share_a_task_with(self, signed_in, world):
        make_task(board=world["board"], title="Not theirs", assignees=[world["stranger"]])
        db.session.commit()

        page = board_page(signed_in(world["maria"]), world["board"].id)
        assert "Sam Okoro" in page
        assert "Stranger" not in page
        assert "Add a person" not in page

        admin_page = board_page(signed_in(world["admin"]), world["board"].id)
        assert "Stranger" in admin_page
        assert "Add a person" in admin_page


class TestTheListOfBoards:
    """docs/BOARD_DESIGN.md: a tile for each board, as its reader sees it."""

    def test_a_tile_counts_only_what_the_reader_may_see(self, signed_in, world):
        for title in ("Not theirs", "Nor this"):
            make_task(board=world["board"], title=title, assignees=[world["stranger"]])
        db.session.commit()

        def todo_on(page: str) -> str:
            return re.search(r"<dt>To do</dt> <dd>(\d+)</dd>", flat(page)).group(1)

        mine = signed_in(world["maria"]).get("/boards").get_data(as_text=True)
        assert todo_on(mine) == "1"
        assert "Sam Okoro" in mine
        assert "Stranger" not in mine

        everything = signed_in(world["admin"]).get("/boards").get_data(as_text=True)
        assert todo_on(everything) == "3"
        assert "Stranger" in everything

    def test_what_is_late_is_said_until_it_is_done(self, world):
        from datetime import date

        board, today = world["board"], date(2027, 3, 4)
        late = date(2027, 3, 3)
        tasks = [
            make_task(board=board, title="Late", assignees=[world["sam"]], due_date=late),
            make_task(board=board, title="Today", assignees=[world["sam"]], due_date=today),
            make_task(
                board=board,
                title="Finished",
                assignees=[world["sam"]],
                due_date=late,
                status="done",
            ),
            make_task(board=board, title="Stopped", assignees=[world["sam"]], status="paused"),
        ]
        summary = board_service.summarise(tasks, today=today)
        assert summary.overdue == 1
        assert summary.total == 4
        assert summary.counts == {"todo": 2, "in_progress": 0, "waiting": 1, "done": 1}
        assert summary.people == [world["sam"]]

    def test_a_board_with_nothing_on_it_says_so(self, signed_in, world):
        make_board(name="Fresh", actor=world["admin"])
        db.session.commit()
        page = signed_in(world["admin"]).get("/boards").get_data(as_text=True)
        assert "No tasks yet" in page
        assert "New board" in page


class TestTheCardsOnATask:
    """An admin changes the people, labels, date and priority in place."""

    def test_only_an_admin_is_given_the_choices(self, signed_in, world):
        url = f"/tasks/{world['task'].id}/panel"
        assert "data-fact=" in signed_in(world["admin"]).get(url).get_data(as_text=True)
        body = signed_in(world["maria"]).get(url).get_data(as_text=True)
        assert "data-fact=" not in body
        assert world["stranger"].name not in body

    def test_the_status_menu_offers_only_what_the_rules_allow(self, signed_in, world):
        url = f"/tasks/{world['task'].id}/panel"
        admin = signed_in(world["admin"])
        assert 'data-action="release"' not in admin.get(url).get_data(as_text=True)
        signed_in(world["maria"]).post(f"/api/tasks/{world['task'].id}/start", json={})
        body = signed_in(world["admin"]).get(url).get_data(as_text=True)
        assert 'data-action="release"' in body
        assert 'data-action="complete"' in body
