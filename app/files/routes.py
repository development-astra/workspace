"""Downloading a file (specification sections 3, 11 and 12).

    GET /attachments/<id> checks permission, then redirects to a signed
    link lasting 5 minutes with a download disposition.

Two routes, because the signed link has to come from somewhere. With
Spaces it comes from the bucket; locally it comes from `/files/<token>`,
which is the same bargain in a smaller shop: a signature this application
made, an expiry it set, and nothing readable without both.

Everything is sent as an attachment. A file a colleague downloads from a
work tool is a file they will trust, so none of it is ever rendered in the
browser (section 12).
"""

from __future__ import annotations

from flask import Blueprint, abort, redirect, send_file
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Attachment
from app.services import attachments as attachment_service
from app.services import storage

bp = Blueprint("files", __name__)


@bp.get("/attachments/<int:attachment_id>")
@login_required
def download(attachment_id: int):
    row = db.session.get(Attachment, attachment_id)
    if row is None or row.deleted_at is not None:
        abort(404)

    try:
        link = attachment_service.download_url(row, actor=current_user)
    except attachment_service.NotAllowed:
        # Section 3: never 403 here. A file belongs to a task, and a task a
        # person cannot see does not exist as far as they are told.
        abort(404)
    except attachment_service.AttachmentError:
        abort(404)

    return redirect(link)


@bp.get("/files/<token>")
def serve(token: str):
    """The local storage back end's signed link.

    No sign-in check: the signature is the permission, exactly as it is
    with a presigned bucket link, and it lasts five minutes.
    """
    store = storage.current()
    if not isinstance(store, storage.LocalStorage):
        abort(404)

    try:
        claim = store.read_token(token)
        handle = store.open(claim["key"])
    except storage.StorageError:
        abort(404)

    return send_file(
        handle,
        mimetype="application/octet-stream",
        as_attachment=True,
        download_name=claim["filename"],
        max_age=0,
    )
