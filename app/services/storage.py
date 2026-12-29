"""Where uploaded files actually live (specification section 11).

    App Platform's disk is erased on every deployment, so files MUST go to
    Spaces in production.
    Put storage behind one interface with SpacesStorage and LocalStorage
    versions.

Both versions answer the same three questions: put these bytes somewhere,
give me a link that works for five minutes, and forget this object. Nothing
above this module knows which one is in use.

A local link is signed with the application's secret and carries its own
expiry, so the development path behaves like the production one: a link
that has been sitting in a chat window for an hour does not work.
"""

from __future__ import annotations

import abc
import os
import pathlib
import secrets
import shutil
from typing import BinaryIO

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

#: Section 11: "a signed link lasting 5 minutes".
LINK_SECONDS = 300

#: The salt keeps these tokens from being usable anywhere else the same
#: secret signs something.
_SALT = "astra-attachment-link"


class StorageError(RuntimeError):
    """The object could not be stored or fetched."""


def new_key(extension: str = "") -> str:
    """A random name that does not contain the filename (section 11)."""
    name = secrets.token_urlsafe(24).replace("-", "_")
    suffix = f".{extension}" if extension else ""
    # Two levels of folder, so no single directory ends up with every file.
    return f"attachments/{name[:2]}/{name}{suffix}"


class Storage(abc.ABC):
    """The one interface the rest of the application sees."""

    @abc.abstractmethod
    def put(self, key: str, stream: BinaryIO, *, content_type: str) -> None: ...

    @abc.abstractmethod
    def download_url(self, key: str, *, filename: str, seconds: int = LINK_SECONDS) -> str: ...

    @abc.abstractmethod
    def delete(self, key: str) -> None: ...

    @abc.abstractmethod
    def open(self, key: str) -> BinaryIO: ...


class LocalStorage(Storage):
    """Files on this machine's disk. Development and tests only.

    Section 11 is explicit that production uses Spaces, because App
    Platform wipes the disk on every deployment.
    """

    def __init__(self, root: str | pathlib.Path, *, secret: str, base_url: str = "") -> None:
        """`base_url` is empty in the application: see `build` for why."""
        self.root = pathlib.Path(root).resolve()
        self.base_url = base_url.rstrip("/")
        self._signer = URLSafeTimedSerializer(secret, salt=_SALT)

    def _path(self, key: str) -> pathlib.Path:
        # A key is ours, not a person's, but join it safely anyway.
        path = (self.root / key).resolve()
        if not str(path).startswith(str(self.root)):
            raise StorageError("That key is outside the storage directory.")
        return path

    def put(self, key: str, stream: BinaryIO, *, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as out:
            shutil.copyfileobj(stream, out)

    def open(self, key: str) -> BinaryIO:
        try:
            return open(self._path(key), "rb")
        except OSError as exc:
            raise StorageError(str(exc)) from exc

    def download_url(self, key: str, *, filename: str, seconds: int = LINK_SECONDS) -> str:
        token = self._signer.dumps({"key": key, "filename": filename})
        return f"{self.base_url}/files/{token}"

    def read_token(self, token: str, *, seconds: int = LINK_SECONDS) -> dict:
        """What a signed link says, or raise. Used by the route that serves it."""
        try:
            return self._signer.loads(token, max_age=seconds)
        except SignatureExpired as exc:
            raise StorageError("That link has expired. Open the task again.") from exc
        except BadSignature as exc:
            raise StorageError("That link is not valid.") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(str(exc)) from exc


class SpacesStorage(Storage):
    """DigitalOcean Spaces, which speaks S3 (section 15).

    The bucket is private: nothing is ever public, and every link is signed
    and short-lived.
    """

    def __init__(
        self,
        *,
        region: str,
        endpoint: str,
        bucket: str,
        key: str,
        secret: str,
    ) -> None:
        import boto3

        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint,
            aws_access_key_id=key,
            aws_secret_access_key=secret,
        )

    def put(self, key: str, stream: BinaryIO, *, content_type: str) -> None:
        self.client.upload_fileobj(
            stream,
            self.bucket,
            key,
            ExtraArgs={"ContentType": content_type, "ACL": "private"},
        )

    def open(self, key: str) -> BinaryIO:
        answer = self.client.get_object(Bucket=self.bucket, Key=key)
        return answer["Body"]

    def download_url(self, key: str, *, filename: str, seconds: int = LINK_SECONDS) -> str:
        safe = filename.replace('"', "")
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                # Section 11: a download disposition, never served inline.
                "ResponseContentDisposition": f'attachment; filename="{safe}"',
            },
            ExpiresIn=seconds,
        )

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


def build(config) -> Storage:
    """The storage this configuration asks for."""
    if config.STORAGE_BACKEND == "spaces":
        return SpacesStorage(
            region=config.SPACES_REGION,
            endpoint=config.SPACES_ENDPOINT,
            bucket=config.SPACES_BUCKET,
            key=config.SPACES_KEY,
            secret=config.SPACES_SECRET,
        )
    # No base URL on purpose. A download link is followed straight away by
    # the browser that asked for it, so it is resolved against whatever host
    # the person is already on - which is right behind a proxy, on a
    # colleague's machine and in a test server on a random port alike.
    # APP_BASE_URL is for links that leave the application, such as an
    # invitation, and this is not one of those.
    return LocalStorage(os.fspath(config.LOCAL_STORAGE_DIR), secret=config.SECRET_KEY)


def current() -> Storage:
    """The storage this application was built with."""
    from flask import current_app

    store = current_app.extensions.get("astra_storage")
    if store is None:
        raise StorageError("Storage was not set up for this application.")
    return store
