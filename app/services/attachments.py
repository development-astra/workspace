"""Files on a task (specification sections 3 and 11).

    Limit: 25 MB per file and 20 files per task. [A11]
    Allow common images, PDF, Office files, text, CSV and ZIP. Check the
    actual content type as well as the extension. Reject SVG and HTML.
    Keep the bucket private. Use random storage keys that do not contain
    the filename.
    Deleting a file marks it deleted, then the background worker removes
    the stored object.

The rules live here; `app.services.storage` only knows how to keep bytes,
and `app.services.filetypes` only knows what the bytes are.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import BinaryIO

from flask import current_app
from sqlalchemy import select

from app.extensions import db
from app.models import Attachment, Task, User
from app.services import filetypes, storage
from app.services.permissions import can_see_task, can_upload, is_admin
from app.services.tasks import touch

FILENAME_MAX = 255

#: Control characters, path separators and the characters Windows refuses.
_UNSAFE = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


class AttachmentError(ValueError):
    """A file the specification does not allow."""


class NotAllowed(AttachmentError):
    """The person may see the task but not add to it (section 3)."""


class TooLarge(AttachmentError):
    """Over the 25 MB limit in section 11."""


def clean_filename(value: str | None) -> str:
    """Keep the name a person recognises, minus anything that could travel."""
    name = (value or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE.sub("", name).strip().strip(".")
    if not name:
        raise AttachmentError("That file has no name.")
    if len(name) > FILENAME_MAX:
        stem, _, extension = name.rpartition(".")
        keep = FILENAME_MAX - len(extension) - 1
        name = f"{stem[:keep]}.{extension}" if extension else name[:FILENAME_MAX]
    return name


def attachments_on(task_id: int) -> list[Attachment]:
    return list(
        db.session.scalars(
            select(Attachment)
            .where(Attachment.task_id == task_id, Attachment.deleted_at.is_(None))
            .order_by(Attachment.created_at, Attachment.id)
        )
    )


def count_on(task_id: int) -> int:
    return (
        db.session.scalar(
            select(db.func.count())
            .select_from(Attachment)
            .where(Attachment.task_id == task_id, Attachment.deleted_at.is_(None))
        )
        or 0
    )


def _limits() -> tuple[int, int]:
    config = current_app.config
    return config["MAX_ATTACHMENT_BYTES"], config["MAX_ATTACHMENTS_PER_TASK"]


def _size_of(stream: BinaryIO) -> int:
    here = stream.tell()
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(here)
    return size


def add_attachment(
    task: Task,
    *,
    filename: str,
    stream: BinaryIO,
    actor: User,
    now: datetime,
) -> Attachment:
    """Check everything first, then store the bytes, then record the row.

    In that order: a file that is refused must leave nothing behind, and a
    row must never point at an object that was never written.
    """
    if not can_upload(actor, task):
        raise NotAllowed(
            "You can add files while you are working on this task. "
            "Start it first, or ask whoever has it."
        )

    max_bytes, max_files = _limits()

    if count_on(task.id) >= max_files:
        raise AttachmentError(f"A task can hold {max_files} files. Delete one first.")

    name = clean_filename(filename)

    stream.seek(0)
    head = stream.read(filetypes.SNIFF_BYTES)
    stream.seek(0)
    try:
        _, content_type = filetypes.check(name, head)
    except filetypes.FileRefused as exc:
        raise AttachmentError(str(exc)) from exc

    size = _size_of(stream)
    if size == 0:
        raise AttachmentError("That file is empty.")
    if size > max_bytes:
        megabytes = max_bytes // (1024 * 1024)
        raise TooLarge(f"Files can be up to {megabytes} MB. That one is bigger.")

    key = storage.new_key(filetypes.extension_of(name))
    storage.current().put(key, stream, content_type=content_type)

    attachment = Attachment(
        task_id=task.id,
        uploaded_by=actor.id,
        storage_key=key,
        filename=name,
        content_type=content_type,
        size_bytes=size,
    )
    db.session.add(attachment)
    db.session.flush()
    touch(task)
    return attachment


def download_url(attachment: Attachment, *, actor: User) -> str:
    """Section 11: check permission, then a signed link lasting 5 minutes."""
    if attachment.deleted_at is not None:
        raise AttachmentError("That file has been deleted.")
    if not can_see_task(actor, attachment.task):
        # The caller turns this into a 404: section 3 says a task's
        # existence is not revealed, and nor is a file on it.
        raise NotAllowed("No such file.")
    return storage.current().download_url(attachment.storage_key, filename=attachment.filename)


def delete_attachment(attachment: Attachment, *, actor: User, now: datetime) -> Attachment:
    """The person who uploaded it, or an admin.

    Marked deleted here; the background worker removes the stored object
    afterwards, so a slow or unreachable bucket cannot hold up the request.
    """
    if not can_see_task(actor, attachment.task):
        raise NotAllowed("No such file.")
    if attachment.uploaded_by != actor.id and not is_admin(actor):
        raise NotAllowed("You can only delete files you added.")

    if attachment.deleted_at is None:
        attachment.deleted_at = now
        db.session.flush()
        touch(attachment.task)
    return attachment


# --------------------------------------------------------------------------
# What the background worker does with the deleted ones (sections 10 and 11)
# --------------------------------------------------------------------------


def deleted_ids(*, limit: int = 50) -> list[int]:
    return list(
        db.session.scalars(
            select(Attachment.id)
            .where(Attachment.deleted_at.is_not(None))
            .order_by(Attachment.deleted_at)
            .limit(limit)
        )
    )


def purge(attachment_id: int) -> bool:
    """Remove the stored object, then the row. True when one was removed.

    The row goes only once the object has: if the bucket refuses, the row
    stays and the next pass tries again, which is why this is the worker's
    job and not the request's.
    """
    attachment = db.session.get(Attachment, attachment_id)
    if attachment is None or attachment.deleted_at is None:
        return False

    storage.current().delete(attachment.storage_key)
    db.session.delete(attachment)
    db.session.flush()
    return True


def human_size(size_bytes: int) -> str:
    """A file's size as a person would say it.

    Whole numbers below a megabyte, one decimal above: "812 KB", "2.4 MB".
    """
    if size_bytes < 1024:
        return f"{size_bytes} bytes"
    kilobytes = size_bytes / 1024
    if kilobytes < 1024:
        return f"{kilobytes:.0f} KB"
    return f"{kilobytes / 1024:.1f} MB"
