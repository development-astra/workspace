"""Comments (specification sections 3, 6, 9 and assumption A2).

The rule worth proving is A2: an assignee who is not working may comment,
but only while nobody else holds the task. Otherwise a comment would be a
way of working on a locked task, which is the one thing section 4 exists to
prevent.

Section 9 also says who hears about it: "Current worker and admins, except
the author", in the same transaction as the comment itself.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.models import Comment, Notification
from app.services import comments as comment_service
from app.services.notifications import Kind
from tests.factories import make_admin, make_board, make_member, make_task

NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


@pytest.fixture()
def world(db_session):
    admin = make_admin(name="Priya Nair", email="priya@example.test")
    other_admin = make_admin(name="Omar Haddad", email="omar@example.test")
    maria = make_member(name="Maria Santos", email="maria@example.test", whatsapp="+15550100111")
    sam = make_member(name="Sam Okoro", email="sam@example.test", whatsapp="+15550100222")
    stranger = make_member(name="Stranger", email="stranger@example.test")
    board = make_board(name="Operations", actor=admin)
    task = make_task(board=board, title="Chase the invoice", assignees=[maria, sam], actor=admin)
    db.session.commit()
    return {
        "admin": admin,
        "other_admin": other_admin,
        "maria": maria,
        "sam": sam,
        "stranger": stranger,
        "board": board,
        "task": task,
    }


def say(client, task_id: int, body: str):
    return client.post(f"/api/tasks/{task_id}/comments", json={"body": body})


def notifications_for(user_id: int, kind: str) -> list[Notification]:
    return list(
        db.session.scalars(
            db.select(Notification).where(
                Notification.user_id == user_id, Notification.kind == kind
            )
        )
    )


class TestWhoMayComment:
    def test_the_worker_comments(self, signed_in, world):
        client = signed_in(world["maria"])
        client.post(f"/api/tasks/{world['task'].id}/start", json={})

        response = say(client, world["task"].id, "Left a message with reception.")
        assert response.status_code == 200
        assert response.get_json()["comments"][0]["body"] == "Left a message with reception."

    def test_an_assignee_comments_while_nobody_is_working(self, signed_in, world):
        """Assumption A2, the only reason this is not a plain no."""
        response = say(signed_in(world["sam"]), world["task"].id, "I can take this tomorrow.")
        assert response.status_code == 200

    def test_an_assignee_cannot_comment_while_somebody_else_works(self, signed_in, world):
        signed_in(world["maria"]).post(f"/api/tasks/{world['task'].id}/start", json={})

        response = say(signed_in(world["sam"]), world["task"].id, "Any news?")
        assert response.status_code == 409
        assert "Maria Santos is working on this task" in response.get_json()["error"]["message"]

    def test_an_admin_always_comments(self, signed_in, world):
        signed_in(world["maria"]).post(f"/api/tasks/{world['task'].id}/start", json={})
        assert say(signed_in(world["admin"]), world["task"].id, "Thanks.").status_code == 200

    def test_somebody_not_assigned_gets_a_404(self, signed_in, world):
        response = say(signed_in(world["stranger"]), world["task"].id, "Hello?")
        assert response.status_code == 404

    def test_signed_out_is_a_401(self, client, world):
        response = client.post(f"/api/tasks/{world['task'].id}/comments", json={"body": "Hello?"})
        assert response.status_code == 401


class TestEditingAndDeleting:
    def test_the_author_edits_their_own(self, signed_in, world):
        client = signed_in(world["sam"])
        comment_id = say(client, world["task"].id, "First go").get_json()["comments"][0]["id"]

        response = client.patch(f"/api/comments/{comment_id}", json={"body": "Second go"})
        assert response.get_json()["comments"][0]["body"] == "Second go"
        assert response.get_json()["comments"][0]["edited_at"] is not None

    def test_nobody_edits_somebody_elses_words(self, signed_in, world):
        """Not even an admin: a task's record is worth less once it can be
        rewritten by somebody who was not there."""
        comment_id = say(signed_in(world["sam"]), world["task"].id, "First go").get_json()[
            "comments"
        ][0]["id"]

        response = signed_in(world["admin"]).patch(
            f"/api/comments/{comment_id}", json={"body": "Something else"}
        )
        assert response.status_code == 409

    def test_the_author_deletes_their_own(self, signed_in, world):
        client = signed_in(world["sam"])
        comment_id = say(client, world["task"].id, "Never mind").get_json()["comments"][0]["id"]

        assert client.delete(f"/api/comments/{comment_id}").get_json()["comments"] == []

    def test_an_admin_deletes_anybodys(self, signed_in, world):
        comment_id = say(signed_in(world["sam"]), world["task"].id, "Oops").get_json()["comments"][
            0
        ]["id"]

        assert signed_in(world["admin"]).delete(f"/api/comments/{comment_id}").status_code == 200

    def test_a_member_cannot_delete_another_members(self, signed_in, world):
        comment_id = say(signed_in(world["sam"]), world["task"].id, "Mine").get_json()["comments"][
            0
        ]["id"]

        response = signed_in(world["maria"]).delete(f"/api/comments/{comment_id}")
        assert response.status_code == 409

    def test_a_deleted_comment_is_marked_not_removed(self, signed_in, world):
        client = signed_in(world["sam"])
        comment_id = say(client, world["task"].id, "Gone").get_json()["comments"][0]["id"]
        client.delete(f"/api/comments/{comment_id}")

        db.session.expire_all()
        row = db.session.get(Comment, comment_id)
        assert row is not None
        assert row.deleted_at is not None

    def test_a_deleted_comment_cannot_be_found_again(self, signed_in, world):
        client = signed_in(world["sam"])
        comment_id = say(client, world["task"].id, "Gone").get_json()["comments"][0]["id"]
        client.delete(f"/api/comments/{comment_id}")

        assert client.patch(f"/api/comments/{comment_id}", json={"body": "back"}).status_code == 404


class TestWhoIsTold:
    def test_the_worker_and_the_admins_hear_about_it(self, signed_in, world):
        """Section 9: "Current worker and admins, except the author"."""
        task = world["task"]
        signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={})
        say(signed_in(world["admin"]), task.id, "Any luck?")

        db.session.expire_all()
        assert notifications_for(world["maria"].id, Kind.COMMENTED)
        assert notifications_for(world["other_admin"].id, Kind.COMMENTED)

    def test_the_author_is_not_told_about_their_own(self, signed_in, world):
        task = world["task"]
        signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={})
        say(signed_in(world["admin"]), task.id, "Any luck?")

        db.session.expire_all()
        assert notifications_for(world["admin"].id, Kind.COMMENTED) == []

    def test_an_assignee_who_is_not_working_is_not_told(self, signed_in, world):
        """Section 9 names the worker and the admins, and nobody else."""
        task = world["task"]
        signed_in(world["maria"]).post(f"/api/tasks/{task.id}/start", json={})
        say(signed_in(world["admin"]), task.id, "Any luck?")

        db.session.expire_all()
        assert notifications_for(world["sam"].id, Kind.COMMENTED) == []

    def test_the_notification_arrives_with_the_comment(self, world):
        """Section 9: in the same transaction, so a rollback takes both."""
        task, admin = world["task"], world["admin"]
        comment_service.add_comment(task, "In the same breath", actor=admin, now=NOW)
        # Not committed yet, and already there.
        assert db.session.scalar(
            db.select(db.func.count())
            .select_from(Notification)
            .where(Notification.kind == Kind.COMMENTED)
        )
        db.session.rollback()
        assert comment_service.count_on(task.id) == 0

    def test_telling_people_twice_is_not_possible(self, world):
        """Section 9: a dedupe key, so a retry cannot repeat itself."""
        task, admin, maria = world["task"], world["admin"], world["maria"]
        comment = comment_service.add_comment(task, "Once", actor=admin, now=NOW)
        db.session.commit()

        from app.services import notifications

        notifications.notify_all(
            [maria.id],
            kind=Kind.COMMENTED,
            task_id=task.id,
            dedupe_key=f"comment:{comment.id}",
        )
        db.session.commit()

        assert len(notifications_for(maria.id, Kind.COMMENTED)) == 1


class TestWhatACommentMayBe:
    def test_an_empty_comment_is_refused(self, signed_in, world):
        assert say(signed_in(world["admin"]), world["task"].id, "   ").status_code == 400

    def test_a_very_long_comment_is_refused(self, signed_in, world):
        assert say(signed_in(world["admin"]), world["task"].id, "x" * 4001).status_code == 400

    def test_a_comment_is_text_not_markup(self, signed_in, world):
        """Section 12: escaped by the template, and stored exactly as typed."""
        body = "<script>alert('hi')</script>"
        response = say(signed_in(world["admin"]), world["task"].id, body)
        assert response.get_json()["comments"][0]["body"] == body

    def test_the_conversation_reads_oldest_first(self, signed_in, world):
        client = signed_in(world["admin"])
        for text in ("One", "Two", "Three"):
            say(client, world["task"].id, text)

        body = client.get(f"/api/tasks/{world['task'].id}/comments").get_json()
        assert [row["body"] for row in body["comments"]] == ["One", "Two", "Three"]

    def test_a_comment_marks_the_task_as_changed(self, signed_in, world):
        task = world["task"]
        before = task.updated_at
        say(signed_in(world["admin"]), task.id, "Something new")

        db.session.expire_all()
        assert task.updated_at > before
