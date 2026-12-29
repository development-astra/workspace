"""What a task is allowed to carry (specification section 11).

    Allow common images, PDF, Office files, text, CSV and ZIP. Check the
    actual content type as well as the extension. Reject SVG and HTML.

The browser's `Content-Type` is a claim, not a fact, so it is never used to
decide anything: the extension says what the file is meant to be, the first
few bytes say what it is, and the upload is refused unless those agree.

SVG and HTML are refused outright because both can carry script, and a file
a colleague downloads from a work tool is a file they will trust.
"""

from __future__ import annotations

import re

#: What a reader can do with the bytes, rather than the exact format. Two
#: files in the same family cannot be told apart by their first bytes, and
#: pretending otherwise would be a check that only looks like one.
JPEG = "jpeg"
PNG = "png"
GIF = "gif"
WEBP = "webp"
PDF = "pdf"
ZIP = "zip"
OLE = "ole"
TEXT = "text"

#: extension -> (family, stored content type)
ALLOWED: dict[str, tuple[str, str]] = {
    "jpg": (JPEG, "image/jpeg"),
    "jpeg": (JPEG, "image/jpeg"),
    "png": (PNG, "image/png"),
    "gif": (GIF, "image/gif"),
    "webp": (WEBP, "image/webp"),
    "pdf": (PDF, "application/pdf"),
    "txt": (TEXT, "text/plain"),
    "md": (TEXT, "text/markdown"),
    "csv": (TEXT, "text/csv"),
    "log": (TEXT, "text/plain"),
    "zip": (ZIP, "application/zip"),
    "docx": (ZIP, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": (ZIP, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": (ZIP, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "doc": (OLE, "application/msword"),
    "xls": (OLE, "application/vnd.ms-excel"),
    "ppt": (OLE, "application/vnd.ms-powerpoint"),
}

#: Refused whatever the bytes say, because both can carry script.
REFUSED = frozenset({"svg", "svgz", "html", "htm", "xhtml", "xml", "js", "mjs", "shtml"})

#: Enough bytes for every signature below, with room to spare.
SNIFF_BYTES = 512

_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", JPEG),
    (b"\x89PNG\r\n\x1a\n", PNG),
    (b"GIF87a", GIF),
    (b"GIF89a", GIF),
    (b"%PDF-", PDF),
    (b"PK\x03\x04", ZIP),
    (b"PK\x05\x06", ZIP),
    (b"PK\x07\x08", ZIP),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", OLE),
)

#: A text file that starts with a tag is markup, whatever it is called.
_MARKUP = re.compile(rb"^\s*(<\?xml|<!DOCTYPE|<svg|<html|<!--)", re.IGNORECASE)


class FileRefused(ValueError):
    """The file is not one of the kinds section 11 allows."""


def extension_of(filename: str) -> str:
    name = (filename or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[1].lower()


def family_of(head: bytes) -> str | None:
    """The family the first bytes say this is, or None when they say nothing."""
    for signature, family in _SIGNATURES:
        if head.startswith(signature):
            return family
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return WEBP
    return None


def looks_like_text(head: bytes) -> bool:
    """Plain text has no NUL bytes and decodes as UTF-8."""
    if b"\x00" in head:
        return False
    stripped = head.lstrip(b"\xef\xbb\xbf")
    try:
        stripped.decode("utf-8")
    except UnicodeDecodeError:
        # A cut-off multi-byte character at the end of the sample is fine.
        try:
            stripped[:-3].decode("utf-8")
        except UnicodeDecodeError:
            return False
    return True


def check(filename: str, head: bytes) -> tuple[str, str]:
    """Return (family, content type) or raise FileRefused.

    `head` is the first `SNIFF_BYTES` of the file, read by the caller.
    """
    extension = extension_of(filename)

    if extension in REFUSED:
        raise FileRefused(
            f"{extension.upper()} files are not allowed, because they can carry scripts."
        )
    if extension not in ALLOWED:
        kinds = "images, PDFs, Office documents, text, CSV and ZIP"
        raise FileRefused(f"That kind of file is not allowed. Astra Tasks takes {kinds}.")

    expected, content_type = ALLOWED[extension]
    found = family_of(head)

    if expected == TEXT:
        if found is not None:
            raise FileRefused(f"That file is not the {extension.upper()} file it claims to be.")
        if _MARKUP.match(head):
            raise FileRefused("Markup files are not allowed, because they can carry scripts.")
        if not looks_like_text(head):
            raise FileRefused(f"That file is not the {extension.upper()} file it claims to be.")
        return expected, content_type

    if found != expected:
        raise FileRefused(f"That file is not the {extension.upper()} file it claims to be.")

    return expected, content_type
