"""The screens of section 7 that belong to the whole application.

The dashboard (7.2), the handover feed (7.6), search, help, and the top
bar of 7.1 with its board picker, search box, sort control and profile
menu. The services behind them are tested on their own; what is tested
here is that each screen exists, says the right thing when it is empty,
and never shows a person something section 3 keeps from them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.services import handover
from app.services.clock import today_for
from tests.factories import make_admin, make_board, make_member, make_task

MONDAY = datetime(2026, 3, 9, 9, 0, tzinfo=UTC)


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(
        name="Maria Santos", email="maria@example.test", shifts=[(0, "08:00", "17:00")]
    )
    sam = make_member(name="Sam Okoro", email="sam@example.test")
    ops = make_board(name="Operations", actor=admin)
    marketing = make_board(name="Marketing", actor=admin)

    hers = make_task(
        board=ops, title="Chase the invoice", assignees=[maria], actor=admin, position=1024
    )
    his = make_task(
        board=marketing,
        title="Book the photographer",
        assignees=[sam],
        actor=admin,
        position=2048,
    )
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "ops": ops,
        "marketing": marketing,
        "hers": hers,
        "his": his,
    }


def page(client, path: str, status: int = 200) -> str:
    response = client.get(path)
    assert response.status_code == status, response.get_data(as_text=True)[:400]
    return response.get_data(as_text=True)


# ---- Every screen exists --------------------------------------------------


SCREENS = ("/", "/handovers", "/search", "/help", "/boards", "/notifications")


class TestEveryScreenExists:
    @pytest.mark.parametrize("path", SCREENS)
    def test_a_member_can_open_it(self, signed_in, world, path):
        assert "<main" in page(signed_in(world["maria"]), path)

    @pytest.mark.parametrize("path", SCREENS)
    def test_an_admin_can_open_it(self, signed_in, world, path):
        assert "<main" in page(signed_in(world["admin"]), path)

    @pytest.mark.parametrize("path", SCREENS)
    def test_a_visitor_is_sent_to_the_login(self, client, world, path):
        response = client.get(path)
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]

    def test_nothing_is_a_placeholder_any_more(self, signed_in, world):
        """Step 9 of section 16: every screen in section 7 exists."""
        for path in SCREENS:
            assert "of the build order" not in page(signed_in(world["admin"]), path)


# ---- The dashboard (7.2) --------------------------------------------------


class TestAMembersDashboard:
    def test_it_greets_them_by_name(self, signed_in, world):
        assert "Hello, Maria" in page(signed_in(world["maria"]), "/")

    def test_it_lists_what_they_are_working_on(self, signed_in, world):
        signed_in(world["maria"]).post(f"/api/tasks/{world['hers'].id}/start", json={})
        body = page(signed_in(world["maria"]), "/")
        assert "You are working on" in body
        assert "Chase the invoice" in body

    def test_it_lists_what_is_ready_for_them(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/")
        assert "Ready for you" in body
        assert "Chase the invoice" in body

    def test_it_never_lists_somebody_elses_task(self, signed_in, world):
        assert "Book the photographer" not in page(signed_in(world["maria"]), "/")

    def test_it_lists_what_is_due_soon(self, signed_in, world):
        # The reader's own date, not this machine's: a task due "today" in
        # Manila is not due today in London (section 1).
        world["hers"].due_date = today_for(world["maria"]) + timedelta(days=2)
        db.session.commit()
        body = page(signed_in(world["maria"]), "/")
        assert "Due soon" in body
        assert "Nothing is due in the next week." not in body

    def test_it_says_when_their_shift_ends(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/")
        assert "shift" in body

    def test_somebody_with_no_shifts_is_told_to_ask(self, signed_in, db_session):
        nobody = make_member(name="No Shifts", email="noshifts@example.test", shifts=[])
        db.session.commit()
        assert "No shifts set" in page(signed_in(nobody), "/")

    def test_somebody_with_no_tasks_reads_section_7_8s_sentence(self, signed_in, db_session):
        alone = make_member(name="Alone", email="alone@example.test")
        db.session.commit()
        body = page(signed_in(alone), "/")
        assert "No tasks assigned to you yet. New ones appear here." in body

    def test_an_admins_dashboard_is_not_a_members(self, signed_in, world):
        body = page(signed_in(world["admin"]), "/")
        assert "Ready for you" not in body


class TestAnAdminsDashboard:
    def test_it_shows_who_is_working_on_what(self, signed_in, world):
        signed_in(world["maria"]).post(f"/api/tasks/{world['hers'].id}/start", json={})
        body = page(signed_in(world["admin"]), "/")
        assert "Working right now" in body
        assert "Maria Santos is working on this" in body

    def test_it_shows_handovers_nobody_has_picked_up(self, signed_in, world):
        assert "Waiting for pickup" in page(signed_in(world["admin"]), "/")

    def test_it_shows_paused_and_overdue_and_who_is_on_shift(self, signed_in, world):
        body = page(signed_in(world["admin"]), "/")
        for heading in ("Paused", "Overdue", "On shift now"):
            assert f">{heading}" in body or heading in body

    def test_every_list_says_what_an_empty_one_means(self, signed_in, world):
        body = page(signed_in(world["admin"]), "/")
        assert "Nothing waiting for pickup." in body
        assert "Nothing is paused." in body
        assert "Nothing is overdue." in body

    def test_it_sees_every_board(self, signed_in, world):
        world["his"].due_date = today_for(world["admin"]) - timedelta(days=1)
        db.session.commit()
        assert "Book the photographer" in page(signed_in(world["admin"]), "/")


# ---- The handover feed (7.6) ---------------------------------------------


def hand_over(world):
    shared = make_task(
        board=world["ops"],
        title="Shared task",
        assignees=[world["maria"], world["sam"]],
        actor=world["admin"],
        position=3072,
    )
    db.session.commit()
    handover.start_task(shared.id, world["maria"].id, now=MONDAY)
    handover.hand_over(
        shared.id,
        world["maria"].id,
        to_member_id=world["sam"].id,
        done="Rang Harbour Lane twice.",
        not_done="No purchase order number yet.",
        now=MONDAY,
    )
    db.session.commit()
    return shared


class TestTheHandoverFeed:
    def test_an_empty_feed_says_so(self, signed_in, world):
        assert "No handovers yet" in page(signed_in(world["maria"]), "/handovers")

    def test_a_note_shows_the_task_and_both_halves(self, signed_in, world):
        hand_over(world)
        body = page(signed_in(world["sam"]), "/handovers")
        assert "Shared task" in body
        assert "Rang Harbour Lane twice." in body
        assert "No purchase order number yet." in body

    def test_and_who_left_it_and_who_it_is_for(self, signed_in, world):
        """Both names, and in that order: the line reads from the person
        who left it to the person it is waiting on."""
        hand_over(world)
        body = page(signed_in(world["sam"]), "/handovers")
        people = body.split('class="feed__people')[1].split("</p>")[0]
        assert "Maria Santos" in people
        assert "Sam Okoro" in people
        assert people.index("Maria Santos") < people.index("Sam Okoro")

    def test_somebody_not_on_the_task_reads_nothing(self, signed_in, world):
        hand_over(world)
        outsider = make_member(name="Outsider", email="outsider@example.test")
        db.session.commit()
        assert "Shared task" not in page(signed_in(outsider), "/handovers")

    def test_both_filters_are_offered(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/handovers")
        assert "Waiting for pickup" in body
        assert "System notes" in body

    def test_a_filter_narrows_the_feed(self, signed_in, world):
        hand_over(world)
        body = page(signed_in(world["sam"]), "/handovers?only=system")
        assert "Shared task" not in body
        assert "Nothing matches" in body

    def test_and_offers_a_way_back(self, signed_in, world):
        assert "Clear" in page(signed_in(world["maria"]), "/handovers?only=system")

    def test_an_unknown_filter_is_ignored_rather_than_an_error(self, signed_in, world):
        hand_over(world)
        assert "Shared task" in page(signed_in(world["sam"]), "/handovers?only=sideways")


# ---- Search ---------------------------------------------------------------


class TestSearch:
    def test_with_nothing_typed_it_explains_itself(self, signed_in, world):
        assert "Search your tasks" in page(signed_in(world["maria"]), "/search")

    def test_it_finds_a_task_by_its_title(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/search?q=invoice")
        assert "Chase the invoice" in body
        # The chip shows the figure; the live region says it in words.
        assert "1 task found" in body
        assert "count-chip" in body

    def test_a_result_wears_its_column_dot_and_a_quiet_normal(self, signed_in, world):
        """Six columns of plain text are hard to read down. The status
        carries the board's own colour and a normal priority is muted, so
        what stands out is what is not normal."""
        body = page(signed_in(world["maria"]), "/search?q=invoice")
        assert "status-pill__dot" in body
        assert "priority--normal" in body

    def test_every_result_cell_carries_its_own_heading(self, signed_in, world):
        """On a phone the heading row goes and each row becomes a card."""
        body = page(signed_in(world["maria"]), "/search?q=invoice")
        for label in ("Board", "Status", "Priority", "Due", "Working on it"):
            assert f'data-label="{label}"' in body

    def test_it_never_finds_somebody_elses(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/search?q=photographer")
        assert "Book the photographer" not in body
        assert "Nothing found" in body

    def test_an_admin_finds_every_board(self, signed_in, world):
        assert "Book the photographer" in page(signed_in(world["admin"]), "/search?q=photo")

    def test_the_box_keeps_what_was_typed(self, signed_in, world):
        assert 'value="invoice"' in page(signed_in(world["maria"]), "/search?q=invoice")

    def test_the_sort_control_is_offered_here(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/search?q=invoice")
        assert 'id="sort"' in body

    def test_sorting_keeps_what_was_typed(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/search?q=invoice&sort=due")
        assert 'name="q" value="invoice"' in body

    def test_a_search_is_never_a_pattern(self, signed_in, world):
        assert "Nothing found" in page(signed_in(world["maria"]), "/search?q=%25")


# ---- The top bar (7.1) ----------------------------------------------------


class TestTheTopBar:
    def test_the_board_picker_lists_the_boards_you_can_see(self, signed_in, world):
        body = page(signed_in(world["admin"]), "/")
        assert 'id="board-picker"' in body
        assert "Operations" in body
        assert "Marketing" in body

    def test_a_member_is_offered_every_board_they_can_open(self, signed_in, world):
        # visible_boards decides this; the picker must not be a second
        # answer to the same question.
        body = page(signed_in(world["maria"]), "/")
        assert 'id="board-picker"' in body

    def test_it_takes_you_to_the_board(self, signed_in, world):
        response = signed_in(world["maria"]).get(f"/go-to-board?board={world['ops'].id}")
        assert response.status_code == 302
        assert response.headers["Location"].endswith(f"/boards/{world['ops'].id}")

    def test_a_board_that_is_not_yours_takes_you_nowhere(self, signed_in, world, db_session):
        # Section 3: never a 403, and never a glimpse of what is there.
        response = signed_in(world["maria"]).get("/go-to-board?board=99999")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/boards")

    def test_the_sort_control_is_not_offered_where_there_is_no_list(self, signed_in, world):
        assert 'id="sort"' not in page(signed_in(world["maria"]), "/help")

    def test_but_it_is_on_a_board(self, signed_in, world):
        body = page(signed_in(world["maria"]), f"/boards/{world['ops'].id}")
        assert 'id="sort"' in body

    def test_sorting_a_board_keeps_the_view(self, signed_in, world):
        body = page(signed_in(world["maria"]), f"/boards/{world['ops'].id}?view=list")
        assert 'name="view" value="list"' in body

    def test_the_profile_menu_offers_settings_help_and_sign_out(self, signed_in, world):
        body = page(signed_in(world["maria"]), "/")
        assert "data-profile-menu" in body
        assert ">Settings<" in body
        assert ">Sign out<" in body

    def test_only_an_admin_is_offered_people_and_labels(self, signed_in, world):
        assert ">People<" not in page(signed_in(world["maria"]), "/")
        assert ">People<" in page(signed_in(world["admin"]), "/")

    def test_members_never_see_the_new_task_button(self, signed_in, world):
        assert "Create New Task" not in page(signed_in(world["maria"]), "/")
        assert "Create New Task" in page(signed_in(world["admin"]), "/")


# ---- Help -----------------------------------------------------------------


class TestHelp:
    def test_it_explains_the_lock_the_handover_and_the_pause(self, signed_in, world):
        body = " ".join(page(signed_in(world["maria"]), "/help").split())
        assert "the task locks for everyone else" in body
        assert "what is done" in body.lower()
        assert "the task <strong>pauses</strong>" in body
        assert "Fifteen minutes before your shift ends" in body

    def test_it_is_reachable_from_the_sidebar(self, signed_in, world):
        assert 'href="/help"' in page(signed_in(world["maria"]), "/")
