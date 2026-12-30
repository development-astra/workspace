"""The notifications screen and its badge (specification sections 7.1 and 9).

Section 9's table says who hears about what; those rows are proved where
the events happen. What is proved here is the screen that shows them: that
every kind of event turns into a sentence a person can read, that looking
at the list does not quietly mark it read, and that a task somebody can no
longer see loses its link but keeps its line.
"""

from __future__ import annotations

import pathlib
from datetime import UTC, date, datetime

import pytest

from app.extensions import db
from app.models import Notification
from app.services import notifications as service
from app.services import tasks as task_service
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


def tell(person, task, kind, **data):
    service.notify(user_id=person.id, kind=kind, task_id=task.id, data=data)
    db.session.commit()


def page(client) -> str:
    response = client.get("/notifications")
    assert response.status_code == 200
    return response.get_data(as_text=True)


# ---- The sentences --------------------------------------------------------


class TestWhatItSays:
    def test_every_kind_in_section_9_has_its_own_sentence(self):
        kinds = {value for name, value in vars(service.Kind).items() if not name.startswith("_")}
        assert kinds == set(service.SENTENCES)

    def test_every_kind_has_its_own_mark_as_well(self):
        """A new event must not slip in wearing the fallback bell."""
        kinds = {value for name, value in vars(service.Kind).items() if not name.startswith("_")}
        assert kinds == set(service.ICONS)

    def test_the_marks_are_icons_the_project_ships(self):
        """The project ships only the icons it uses, so a name that is not
        there is a 500 on the screen rather than a missing picture."""
        from app.icons import available_icons

        have = set(available_icons())
        named = {name for name, _ in service.ICONS.values()} | {service.FALLBACK_ICON[0]}
        assert named <= have, named - have

    def test_the_stylesheet_has_a_colour_for_every_tone(self):
        """A tone with no rule behind it is an uncoloured mark, which is
        how the list stops being readable at a glance."""
        css = (pathlib.Path(__file__).resolve().parents[2] / "app/static/css/base.css").read_text(
            encoding="utf-8"
        )
        tones = {tone for _, tone in service.ICONS.values()} | {service.FALLBACK_ICON[1]}
        # "neutral" is the badge's own grey, so it needs no rule of its own.
        missing = [t for t in tones - {"neutral"} if f".notice-row__icon--{t} " not in css]
        assert missing == [], missing

    def test_a_start_names_the_worker(self, signed_in, world):
        tell(
            world["sam"],
            world["task"],
            service.Kind.STARTED,
            worker="Maria Santos",
            title="Chase the invoice",
        )
        body = page(signed_in(world["sam"]))
        assert "Maria Santos started working on this task." in body
        assert "Chase the invoice" in body

    def test_a_handover_names_who_left_it(self, signed_in, world):
        service.notify(
            user_id=world["sam"].id,
            kind=service.Kind.HANDED_OVER,
            task_id=world["task"].id,
            data={"from": "Maria Santos", "title": "Chase the invoice"},
        )
        db.session.commit()
        assert "Maria Santos handed this task to you." in page(signed_in(world["sam"]))

    def test_the_shift_reminder_says_what_to_do(self, signed_in, world):
        tell(
            world["maria"],
            world["task"],
            service.Kind.SHIFT_REMINDER,
            title="Chase the invoice",
            ends_at="2026-01-01T09:00:00+00:00",
        )
        body = page(signed_in(world["maria"]))
        assert "Your shift ends in 15 minutes" in body

    def test_an_event_with_a_name_missing_still_reads(self, world):
        row = Notification(
            user_id=world["maria"].id,
            task_id=world["task"].id,
            kind=service.Kind.STARTED,
            data={},
        )
        # Nothing to put in the gap, so it says the plain thing instead of
        # showing an empty one.
        assert service.sentence(row) == service.FALLBACK

    def test_an_unknown_kind_still_reads(self, world):
        row = Notification(
            user_id=world["maria"].id, task_id=world["task"].id, kind="something_new", data={}
        )
        assert service.sentence(row) == service.FALLBACK


# ---- The screen -----------------------------------------------------------


class TestTheScreen:
    def test_an_empty_list_says_so(self, signed_in, world):
        assert "Nothing yet" in page(signed_in(world["maria"]))

    def test_newest_first(self, signed_in, world):
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="First", title="A")
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Second", title="A")
        body = page(signed_in(world["maria"]))
        assert body.index("Second started") < body.index("First started")

    def test_only_your_own(self, signed_in, world):
        tell(world["sam"], world["task"], service.Kind.STARTED, worker="Maria Santos", title="A")
        assert "Maria Santos started" not in page(signed_in(world["maria"]))

    def test_unread_is_said_in_a_word_not_only_a_colour(self, signed_in, world):
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Sam Okoro", title="A")
        assert ">New<" in page(signed_in(world["maria"]))

    def test_looking_does_not_mark_it_read(self, signed_in, world):
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Sam Okoro", title="A")
        client = signed_in(world["maria"])
        page(client)
        page(client)
        assert service.unread_count(world["maria"].id) == 1

    def test_the_button_marks_everything_read(self, signed_in, world):
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Sam Okoro", title="A")
        client = signed_in(world["maria"])
        response = client.post("/notifications/read", data={}, follow_redirects=True)
        assert response.status_code == 200
        assert service.unread_count(world["maria"].id) == 0

    def test_a_task_you_can_no_longer_see_keeps_its_line_without_a_link(self, signed_in, world):
        tell(
            world["maria"],
            world["task"],
            service.Kind.STARTED,
            worker="Sam Okoro",
            title="Chase the invoice",
        )

        # Taken off the task: section 3 says it no longer exists for her.
        task_service.set_assignees(
            world["task"],
            [world["sam"].id],
            actor=world["admin"],
            version=world["task"].version,
            now=datetime.now(UTC),
        )
        db.session.commit()

        body = page(signed_in(world["maria"]))
        assert "Chase the invoice" in body
        assert f'href="/tasks/{world["task"].id}"' not in body


class TestReadingThemByDay:
    """docs/BOARD_DESIGN.md: a card for each day, in the reader's own zone."""

    def test_the_day_and_the_time_are_the_readers(self, signed_in, world):
        """One minute past four in the afternoon in London is already the
        next morning in Manila (section 11: stored in UTC, shown locally)."""
        world["maria"].timezone = "Asia/Manila"
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Sam Okoro", title="A")
        row = db.session.scalar(db.select(Notification).where(Notification.kind == "task_started"))
        row.created_at = datetime(2020, 3, 1, 16, 1, tzinfo=UTC)
        db.session.commit()

        body = page(signed_in(world["maria"]))
        assert "Monday 2 March 2020" in body
        assert ">00:01<" in body
        assert "UTC" not in body

    def test_days_are_named_as_a_person_would(self):
        today = date(2026, 1, 1)
        assert service.day_label(today, today) == "Today"
        assert service.day_label(date(2025, 12, 31), today) == "Yesterday"
        assert service.day_label(date(2025, 12, 30), today) == "Tuesday 30 December 2025"
        assert service.day_label(date(2026, 1, 1), date(2026, 1, 9)) == "Thursday 1 January"


class TestReadingThemOneAtATime:
    def two(self, world) -> list[int]:
        for name in ("First", "Second"):
            tell(world["maria"], world["task"], service.Kind.STARTED, worker=name, title="A")
        return list(
            db.session.scalars(
                db.select(Notification.id)
                .where(
                    Notification.user_id == world["maria"].id,
                    Notification.kind == service.Kind.STARTED,
                )
                .order_by(Notification.id)
            )
        )

    def test_one_button_marks_one_and_the_unread_list_drops_it(self, signed_in, world):
        first, _ = self.two(world)
        before = service.unread_count(world["maria"].id)
        client = signed_in(world["maria"])
        response = client.post("/notifications/read", data={"id": first, "show": "unread"})
        assert response.headers["Location"].endswith("/notifications?show=unread")
        assert service.unread_count(world["maria"].id) == before - 1

        body = client.get("/notifications?show=unread").get_data(as_text=True)
        assert "Second started" in body
        assert "First started" not in body
        assert "First started" in page(client)

    def test_an_id_that_is_not_a_number_does_not_mark_everything(self, signed_in, world):
        self.two(world)
        before = service.unread_count(world["maria"].id)
        signed_in(world["maria"]).post("/notifications/read", data={"id": "x"})
        assert service.unread_count(world["maria"].id) == before

    def test_nobody_can_mark_somebody_elses(self, signed_in, world):
        first, _ = self.two(world)
        before = service.unread_count(world["maria"].id)
        signed_in(world["sam"]).post("/notifications/read", data={"id": first})
        assert service.unread_count(world["maria"].id) == before

    def test_an_empty_unread_list_says_so(self, signed_in, world):
        body = signed_in(world["maria"]).get("/notifications?show=unread").get_data(as_text=True)
        assert "You are up to date" in body


# ---- The badge ------------------------------------------------------------


class TestTheBadge:
    def test_it_counts_the_unread_on_every_page(self, signed_in, world):
        tell(world["maria"], world["task"], service.Kind.STARTED, worker="Sam Okoro", title="A")
        tell(world["maria"], world["task"], service.Kind.COMMENTED, by="Sam Okoro", title="A")
        body = signed_in(world["maria"]).get("/boards").get_data(as_text=True)
        assert "data-unread" in body
        assert ">2</span>" in body

    def test_nothing_unread_leaves_it_hidden_and_empty(self, signed_in, world):
        """The hook stays, for the browser to fill in; the "0" does not.

        A badge reading "0" would be part of the link's name, which section
        8.6 says must stay exactly what it was when the sidebar collapses.
        """
        body = signed_in(world["maria"]).get("/boards").get_data(as_text=True)
        assert "data-unread" in body
        assert "hidden></span>" in " ".join(body.split())


# ---- Section 9's first row ------------------------------------------------


class TestBeingPutOnATask:
    def new_task(self, admin, member, board):
        """Through the service, because that is what the admin form calls."""
        task = task_service.create_task(
            board_id=board.id,
            title="Order the parts",
            assignee_ids=[member.id],
            actor=admin,
            now=datetime.now(UTC),
        )
        db.session.commit()
        return task

    def test_creating_a_task_tells_its_assignees(self, db_session):
        admin = make_admin(email="boss@example.test")
        member = make_member(email="new@example.test")
        board = make_board(name="Operations", actor=admin)
        task = self.new_task(admin, member, board)

        row = db.session.scalar(db.select(Notification).where(Notification.user_id == member.id))
        assert row is not None
        assert row.kind == service.Kind.ASSIGNED
        assert row.task_id == task.id
        assert service.title_of(row) == "Order the parts"

    def test_it_says_who_put_them_on_it(self, signed_in, db_session):
        admin = make_admin(name="Priya Nair", email="boss@example.test")
        member = make_member(email="new@example.test")
        board = make_board(name="Operations", actor=admin)
        self.new_task(admin, member, board)
        assert "Priya Nair put you on this task." in page(signed_in(member))

    def test_the_admin_who_did_it_is_not_told(self, db_session):
        admin = make_admin(email="boss@example.test")
        member = make_member(email="new@example.test")
        board = make_board(name="Operations", actor=admin)
        self.new_task(admin, member, board)
        assert service.unread_count(admin.id) == 0

    def test_adding_somebody_later_tells_only_them(self, world):
        before = service.unread_count(world["sam"].id)
        extra = make_member(name="Lena Vo", email="lena@example.test")
        db.session.commit()

        task_service.set_assignees(
            world["task"],
            [world["maria"].id, world["sam"].id, extra.id],
            actor=world["admin"],
            version=world["task"].version,
            now=datetime.now(UTC),
        )
        db.session.commit()

        assert service.unread_count(extra.id) == 1
        assert service.unread_count(world["sam"].id) == before

    def test_saving_the_same_list_twice_tells_nobody_twice(self, world):
        extra = make_member(name="Lena Vo", email="lena@example.test")
        db.session.commit()

        for _ in range(2):
            task_service.set_assignees(
                world["task"],
                [world["maria"].id, extra.id],
                actor=world["admin"],
                version=world["task"].version,
                now=datetime.now(UTC),
            )
            db.session.commit()
            task_service.set_assignees(
                world["task"],
                [world["maria"].id],
                actor=world["admin"],
                version=world["task"].version,
                now=datetime.now(UTC),
            )
            db.session.commit()

        told = db.session.scalars(
            db.select(Notification).where(
                Notification.user_id == extra.id,
                Notification.kind == service.Kind.ASSIGNED,
            )
        ).all()
        assert len(told) == 1
