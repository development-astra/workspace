"""Notifications and live updates (specification section 9).

    The browser calls /api/updates every 10 seconds while the tab is
    visible ... No WebSockets in version 1.
    Create notifications in the same transaction as the event.
    Give repeatable events a dedupe_key so a retry cannot create a
    duplicate.

The cursor is the whole design: the browser is told a moment, asks what has
changed since it, and is given a new moment. These check that nothing is
missed across that boundary and that the 404 rule in section 3 covers
notifications and counts as well as tasks.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models import Attachment, Notification
from app.services import attachments as attachment_service
from app.services import notifications as notification_service
from app.services import storage
from app.services.notifications import Kind
from tests.factories import make_admin, make_board, make_member, make_task

PDF = b"%PDF-1.7\n" + b"x" * 64


def an_hour_ago() -> str:
    """A cursor from before this test started, in the form the API uses."""
    moment = datetime.now(UTC) - timedelta(hours=1)
    return str(int(moment.timestamp() * 1_000_000))


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
    stranger = make_member(name="Stranger", email="stranger@example.test")
    board = make_board(name="Operations", actor=admin)
    mine = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    theirs = make_task(board=board, title="Not yours", assignees=[stranger], actor=admin)
    db.session.commit()
    return {
        "admin": admin,
        "maria": maria,
        "sam": sam,
        "stranger": stranger,
        "board": board,
        "mine": mine,
        "theirs": theirs,
    }


class TestTheCursor:
    def test_the_first_call_carries_a_cursor_and_no_tasks(self, signed_in, world):
        """Opening a page should not pull the whole board down twice."""
        body = signed_in(world["maria"]).get("/api/updates").get_json()
        assert body["tasks"] == []
        assert body["cursor"]
        assert body["unread"] == 0

    def test_a_change_after_the_cursor_comes_back(self, signed_in, world):
        client = signed_in(world["maria"])
        cursor = client.get("/api/updates").get_json()["cursor"]

        client.post(f"/api/tasks/{world['mine'].id}/start", json={})

        body = client.get(f"/api/updates?since={cursor}").get_json()
        assert [task["id"] for task in body["tasks"]] == [world["mine"].id]
        assert body["tasks"][0]["status"] == "in_progress"
        assert body["tasks"][0]["worker"]["name"] == "Maria Santos"

    def test_nothing_changed_means_nothing_sent(self, signed_in, world):
        client = signed_in(world["maria"])
        client.post(f"/api/tasks/{world['mine'].id}/start", json={})
        cursor = client.get("/api/updates").get_json()["cursor"]

        assert client.get(f"/api/updates?since={cursor}").get_json()["tasks"] == []

    def test_the_new_cursor_does_not_lose_a_change(self, signed_in, world):
        """Ask again with the cursor you were just given, and the change you
        already saw does not come back, but a later one does."""
        client = signed_in(world["maria"])
        cursor = client.get("/api/updates").get_json()["cursor"]
        client.post(f"/api/tasks/{world['mine'].id}/start", json={})

        first = client.get(f"/api/updates?since={cursor}").get_json()
        assert first["tasks"]

        second = client.get(f"/api/updates?since={first['cursor']}").get_json()
        assert second["tasks"] == []

        client.post(f"/api/tasks/{world['mine'].id}/comments", json={"body": "Still going"})
        third = client.get(f"/api/updates?since={second['cursor']}").get_json()
        assert [task["id"] for task in third["tasks"]] == [world["mine"].id]

    def test_a_board_can_be_asked_about_on_its_own(self, signed_in, world):
        client = signed_in(world["maria"])
        cursor = client.get("/api/updates").get_json()["cursor"]
        client.post(f"/api/tasks/{world['mine'].id}/start", json={})

        other_board = make_board(name="Elsewhere", actor=world["admin"])
        db.session.commit()

        body = client.get(f"/api/updates?since={cursor}&board={other_board.id}").get_json()
        assert body["tasks"] == []

    def test_a_nonsense_cursor_is_a_400(self, signed_in, world):
        assert signed_in(world["maria"]).get("/api/updates?since=yesterday").status_code == 400

    def test_the_cursor_travels_in_a_query_string_unescaped(self, signed_in, world):
        """A time with a +00:00 in it would arrive as a space. A number
        does not, which is why the cursor is one."""
        cursor = signed_in(world["maria"]).get("/api/updates").get_json()["cursor"]
        assert cursor.isdigit()

    def test_signed_out_is_a_401(self, client):
        assert client.get("/api/updates").status_code == 401


class TestWhatAnUpdateCarries:
    def test_a_card_arrives_complete(self, signed_in, world):
        """Section 7.3: the browser redraws a card from this and nothing else."""
        task = world["mine"]
        admin = signed_in(world["admin"])
        admin.post(f"/api/tasks/{task.id}/checklist", json={"text": "Ring reception"})
        admin.post(f"/api/tasks/{task.id}/comments", json={"body": "Rang them"})
        attachment_service.add_attachment(
            task,
            filename="invoice.pdf",
            stream=io.BytesIO(PDF),
            actor=world["admin"],
            now=datetime.now(UTC),
        )
        db.session.commit()

        client = signed_in(world["maria"])
        since = an_hour_ago()
        body = client.get(f"/api/updates?since={since}").get_json()

        card = next(row for row in body["tasks"] if row["id"] == task.id)
        assert card["checklist"] == {"done": 0, "total": 1}
        assert card["counts"] == {"comments": 1, "attachments": 1}
        assert [person["name"] for person in card["assignees"]] == ["Maria Santos", "Sam Okoro"]

    def test_a_member_never_hears_about_a_task_that_is_not_theirs(self, signed_in, world):
        """Section 3: this covers counts and search results too."""
        signed_in(world["admin"]).patch(
            f"/api/tasks/{world['theirs'].id}",
            json={"title": "Changed", "version": world["theirs"].version},
        )

        since = an_hour_ago()
        body = signed_in(world["maria"]).get(f"/api/updates?since={since}").get_json()
        assert world["theirs"].id not in [task["id"] for task in body["tasks"]]

    def test_an_admin_hears_about_everything(self, signed_in, world):
        since = an_hour_ago()
        body = signed_in(world["admin"]).get(f"/api/updates?since={since}").get_json()
        assert {world["mine"].id, world["theirs"].id} <= {task["id"] for task in body["tasks"]}


class TestTheUnreadCount:
    def test_it_counts_only_my_own(self, signed_in, world):
        notification_service.notify(user_id=world["maria"].id, kind=Kind.ASSIGNED)
        notification_service.notify(user_id=world["sam"].id, kind=Kind.ASSIGNED)
        db.session.commit()

        assert signed_in(world["maria"]).get("/api/updates").get_json()["unread"] == 1

    def test_reading_them_brings_it_to_zero(self, signed_in, world):
        notification_service.notify(user_id=world["maria"].id, kind=Kind.ASSIGNED)
        notification_service.notify(user_id=world["maria"].id, kind=Kind.STARTED)
        db.session.commit()

        client = signed_in(world["maria"])
        assert client.post("/api/notifications/read", json={}).get_json()["unread"] == 0
        assert client.get("/api/updates").get_json()["unread"] == 0

    def test_one_can_be_read_on_its_own(self, signed_in, world):
        notification_service.notify(user_id=world["maria"].id, kind=Kind.ASSIGNED)
        notification_service.notify(user_id=world["maria"].id, kind=Kind.STARTED)
        db.session.commit()

        client = signed_in(world["maria"])
        first = client.get("/api/notifications").get_json()["notifications"][0]["id"]

        assert (
            client.post("/api/notifications/read", json={"ids": [first]}).get_json()["unread"] == 1
        )

    def test_nobody_reads_somebody_elses(self, signed_in, world):
        notification_service.notify(user_id=world["sam"].id, kind=Kind.ASSIGNED)
        db.session.commit()
        theirs = db.session.scalar(db.select(Notification))

        signed_in(world["maria"]).post("/api/notifications/read", json={"ids": [theirs.id]})
        db.session.expire_all()
        assert db.session.get(Notification, theirs.id).read_at is None


class TestTheList:
    def test_newest_first(self, signed_in, world):
        for kind in (Kind.ASSIGNED, Kind.STARTED, Kind.COMPLETED):
            notification_service.notify(user_id=world["maria"].id, kind=kind)
        db.session.commit()

        body = signed_in(world["maria"]).get("/api/notifications").get_json()
        assert [row["kind"] for row in body["notifications"]] == [
            Kind.COMPLETED,
            Kind.STARTED,
            Kind.ASSIGNED,
        ]

    def test_only_my_own(self, signed_in, world):
        notification_service.notify(user_id=world["sam"].id, kind=Kind.ASSIGNED)
        db.session.commit()

        body = signed_in(world["maria"]).get("/api/notifications").get_json()
        assert body["notifications"] == []


class TestTheWorkerSweepsDeletedFiles:
    def test_it_removes_the_object_and_then_the_row(self, signed_in, world, app):
        """Section 11: "the background worker removes the stored object"."""
        from app import worker

        client = signed_in(world["admin"])
        client.post(
            f"/api/tasks/{world['mine'].id}/attachments",
            data={"file": (io.BytesIO(PDF), "invoice.pdf")},
            content_type="multipart/form-data",
        )
        row = db.session.scalar(db.select(Attachment))
        key = row.storage_key
        client.delete(f"/api/attachments/{row.id}")

        removed, failed = worker.sweep_deleted_files()
        db.session.commit()

        assert (removed, failed) == (1, 0)
        assert db.session.get(Attachment, row.id) is None
        with pytest.raises(storage.StorageError):
            app.extensions["astra_storage"].open(key)

    def test_it_leaves_the_files_that_are_still_in_use(self, signed_in, world):
        from app import worker

        signed_in(world["admin"]).post(
            f"/api/tasks/{world['mine'].id}/attachments",
            data={"file": (io.BytesIO(PDF), "invoice.pdf")},
            content_type="multipart/form-data",
        )

        assert worker.sweep_deleted_files() == (0, 0)
        assert db.session.scalar(db.select(db.func.count()).select_from(Attachment)) == 1

    def test_a_pass_reports_what_it_swept(self, signed_in, world):
        from app import worker

        client = signed_in(world["admin"])
        client.post(
            f"/api/tasks/{world['mine'].id}/attachments",
            data={"file": (io.BytesIO(PDF), "invoice.pdf")},
            content_type="multipart/form-data",
        )
        row = db.session.scalar(db.select(Attachment))
        client.delete(f"/api/attachments/{row.id}")

        result = worker.run_once(now=datetime.now(UTC))
        assert result.swept == 1
        assert result.failed == 0
        assert not result.quiet
