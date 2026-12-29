"""Files on a task (specification sections 3, 11 and 12).

    Limit: 25 MB per file and 20 files per task.
    Check the actual content type as well as the extension. Reject SVG and
    HTML.
    Keep the bucket private. Use random storage keys that do not contain
    the filename.
    GET /attachments/<id> checks permission, then redirects to a signed
    link lasting 5 minutes with a download disposition.
    Deleting a file marks it deleted, then the background worker removes
    the stored object.

The uploads go through the real route with a real multipart body, and come
back out through the real download route, because the interesting failures
are at the edges: a renamed file, a file on somebody else's task, a link
that outlives its five minutes.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import pytest

from app.extensions import db
from app.models import Attachment
from app.services import attachments as attachment_service
from app.services import storage
from tests.factories import make_admin, make_board, make_member, make_task

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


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


def upload(client, task_id: int, name: str = "invoice.pdf", content: bytes = PDF):
    return client.post(
        f"/api/tasks/{task_id}/attachments",
        data={"file": (io.BytesIO(content), name)},
        content_type="multipart/form-data",
    )


class TestWhoMayUpload:
    def test_an_admin_uploads(self, signed_in, world):
        response = upload(signed_in(world["admin"]), world["task"].id)
        assert response.status_code == 200
        assert response.get_json()["attachments"][0]["filename"] == "invoice.pdf"

    def test_the_worker_uploads(self, signed_in, world):
        client = signed_in(world["maria"])
        client.post(f"/api/tasks/{world['task'].id}/start", json={})
        assert upload(client, world["task"].id).status_code == 200

    def test_an_assignee_who_is_not_working_cannot(self, signed_in, world):
        """Section 3 gives files the same column as the checklist: no."""
        response = upload(signed_in(world["sam"]), world["task"].id)
        assert response.status_code == 409
        assert "Start it first" in response.get_json()["error"]["message"]

    def test_somebody_not_assigned_gets_a_404(self, signed_in, world):
        assert upload(signed_in(world["stranger"]), world["task"].id).status_code == 404

    def test_a_request_with_no_file_is_a_400(self, signed_in, world):
        response = signed_in(world["admin"]).post(
            f"/api/tasks/{world['task'].id}/attachments",
            data={},
            content_type="multipart/form-data",
        )
        assert response.status_code == 400


class TestWhatMayBeUploaded:
    def test_an_image_and_a_pdf_are_fine(self, signed_in, world):
        client = signed_in(world["admin"])
        assert upload(client, world["task"].id, "photo.png", PNG).status_code == 200
        assert upload(client, world["task"].id, "invoice.pdf", PDF).status_code == 200

    def test_an_svg_is_refused(self, signed_in, world):
        response = upload(
            signed_in(world["admin"]), world["task"].id, "drawing.svg", b"<svg></svg>"
        )
        assert response.status_code == 400
        assert "scripts" in response.get_json()["error"]["message"]

    def test_html_renamed_as_a_png_is_refused(self, signed_in, world):
        """Section 11: the bytes are checked, not only the extension."""
        response = upload(
            signed_in(world["admin"]),
            world["task"].id,
            "photo.png",
            b"<!DOCTYPE html><html></html>",
        )
        assert response.status_code == 400
        assert "not the PNG file it claims to be" in response.get_json()["error"]["message"]

    def test_an_empty_file_is_refused(self, signed_in, world):
        response = upload(signed_in(world["admin"]), world["task"].id, "empty.txt", b"")
        assert response.status_code == 400

    def test_a_file_over_the_limit_is_refused(self, signed_in, world, app):
        limit = app.config["MAX_ATTACHMENT_BYTES"]
        too_big = PDF + b"x" * (limit + 1 - len(PDF))
        response = upload(signed_in(world["admin"]), world["task"].id, "huge.pdf", too_big)
        assert response.status_code == 400
        assert "25 MB" in response.get_json()["error"]["message"]

    def test_twenty_files_is_the_limit(self, world, app):
        """Assumption A11. Done through the service: twenty uploads through
        HTTP would be a slow way to count to twenty."""
        task, admin = world["task"], world["admin"]
        for number in range(app.config["MAX_ATTACHMENTS_PER_TASK"]):
            attachment_service.add_attachment(
                task,
                filename=f"page-{number}.pdf",
                stream=io.BytesIO(PDF),
                actor=admin,
                now=NOW,
            )
        db.session.commit()

        with pytest.raises(attachment_service.AttachmentError, match="20 files"):
            attachment_service.add_attachment(
                task, filename="one-more.pdf", stream=io.BytesIO(PDF), actor=admin, now=NOW
            )

    def test_a_path_in_the_name_does_not_travel(self, signed_in, world):
        response = upload(signed_in(world["admin"]), world["task"].id, "../../etc/invoice.pdf", PDF)
        assert response.get_json()["attachments"][0]["filename"] == "invoice.pdf"


class TestHowItIsStored:
    def test_the_key_is_random_and_does_not_contain_the_name(self, signed_in, world):
        upload(signed_in(world["admin"]), world["task"].id, "very-secret-invoice.pdf", PDF)

        row = db.session.scalar(db.select(Attachment))
        assert "very-secret-invoice" not in row.storage_key
        assert row.storage_key.startswith("attachments/")

    def test_the_key_is_never_sent_to_the_browser(self, signed_in, world):
        response = upload(signed_in(world["admin"]), world["task"].id)
        row = db.session.scalar(db.select(Attachment))
        assert row.storage_key not in response.get_data(as_text=True)

    def test_the_stored_type_comes_from_the_file_not_the_browser(self, signed_in, world):
        client = signed_in(world["admin"])
        client.post(
            f"/api/tasks/{world['task'].id}/attachments",
            data={"file": (io.BytesIO(PDF), "invoice.pdf", "text/html")},
            content_type="multipart/form-data",
        )
        row = db.session.scalar(db.select(Attachment))
        assert row.content_type == "application/pdf"

    def test_the_bytes_really_are_on_disk(self, signed_in, world, app):
        upload(signed_in(world["admin"]), world["task"].id, "photo.png", PNG)
        row = db.session.scalar(db.select(Attachment))

        with app.extensions["astra_storage"].open(row.storage_key) as handle:
            assert handle.read() == PNG


class TestDownloading:
    def test_an_assignee_is_redirected_to_a_signed_link(self, signed_in, world):
        upload(signed_in(world["admin"]), world["task"].id)
        row = db.session.scalar(db.select(Attachment))

        response = signed_in(world["sam"]).get(f"/attachments/{row.id}")
        assert response.status_code == 302
        assert "/files/" in response.headers["Location"]

    def test_somebody_not_assigned_gets_a_404(self, signed_in, world):
        upload(signed_in(world["admin"]), world["task"].id)
        row = db.session.scalar(db.select(Attachment))

        response = signed_in(world["stranger"]).get(f"/attachments/{row.id}")
        assert response.status_code == 404

    def test_the_link_serves_the_file_as_a_download(self, signed_in, world):
        upload(signed_in(world["admin"]), world["task"].id, "photo.png", PNG)
        row = db.session.scalar(db.select(Attachment))
        client = signed_in(world["sam"])

        link = client.get(f"/attachments/{row.id}").headers["Location"]
        served = client.get(link[link.index("/files/") :])

        assert served.status_code == 200
        assert served.data == PNG
        # Section 11 and 12: never rendered in the browser.
        assert "attachment" in served.headers["Content-Disposition"]
        assert "photo.png" in served.headers["Content-Disposition"]
        assert served.headers["Content-Type"] == "application/octet-stream"

    def test_a_link_that_has_been_edited_is_a_404(self, signed_in, world):
        upload(signed_in(world["admin"]), world["task"].id)
        row = db.session.scalar(db.select(Attachment))
        client = signed_in(world["admin"])

        link = client.get(f"/attachments/{row.id}").headers["Location"]
        token = link.rsplit("/", 1)[1]
        assert client.get(f"/files/{token[:-4]}zzzz").status_code == 404

    def test_a_link_cannot_be_pointed_at_another_file(self, world, app):
        """The key is inside the signature, so it cannot be swapped."""
        store = app.extensions["astra_storage"]
        link = store.download_url("attachments/aa/one", filename="one.pdf")
        token = link.rsplit("/", 1)[1]
        with pytest.raises(storage.StorageError):
            store.read_token(token.replace("a", "b", 1))


class TestDeleting:
    def test_the_uploader_deletes_their_own(self, signed_in, world):
        client = signed_in(world["admin"])
        upload(client, world["task"].id)
        row = db.session.scalar(db.select(Attachment))

        response = client.delete(f"/api/attachments/{row.id}")
        assert response.status_code == 200
        assert response.get_json()["attachments"] == []

    def test_another_member_cannot_delete_it(self, signed_in, world):
        maria = signed_in(world["maria"])
        maria.post(f"/api/tasks/{world['task'].id}/start", json={})
        upload(maria, world["task"].id)
        row = db.session.scalar(db.select(Attachment))

        response = signed_in(world["sam"]).delete(f"/api/attachments/{row.id}")
        assert response.status_code == 409
        assert "files you added" in response.get_json()["error"]["message"]

    def test_an_admin_deletes_anybodys(self, signed_in, world):
        maria = signed_in(world["maria"])
        maria.post(f"/api/tasks/{world['task'].id}/start", json={})
        upload(maria, world["task"].id)
        row = db.session.scalar(db.select(Attachment))

        assert signed_in(world["admin"]).delete(f"/api/attachments/{row.id}").status_code == 200

    def test_deleting_marks_it_and_leaves_the_object(self, signed_in, world, app):
        """Section 11: the worker removes the stored object afterwards."""
        client = signed_in(world["admin"])
        upload(client, world["task"].id, "photo.png", PNG)
        row = db.session.scalar(db.select(Attachment))
        key = row.storage_key

        client.delete(f"/api/attachments/{row.id}")
        db.session.expire_all()

        assert db.session.get(Attachment, row.id).deleted_at is not None
        with app.extensions["astra_storage"].open(key) as handle:
            assert handle.read() == PNG

    def test_a_deleted_file_cannot_be_downloaded(self, signed_in, world):
        client = signed_in(world["admin"])
        upload(client, world["task"].id)
        row = db.session.scalar(db.select(Attachment))
        client.delete(f"/api/attachments/{row.id}")

        assert client.get(f"/attachments/{row.id}").status_code == 404
