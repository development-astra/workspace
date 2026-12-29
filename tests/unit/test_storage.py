"""Where files live (specification section 11).

    Keep the bucket private. Use random storage keys that do not contain
    the filename.
    GET /attachments/<id> ... redirects to a signed link lasting 5 minutes.
    Put storage behind one interface with SpacesStorage and LocalStorage
    versions.

The local version is the one a developer runs, so these check that it keeps
the same promises the bucket does: a link that is signed, that expires, and
that cannot be edited into a link to something else.
"""

from __future__ import annotations

import io
import time

import pytest

from app.services import storage
from app.services.storage import LocalStorage, StorageError


@pytest.fixture()
def store(tmp_path):
    return LocalStorage(tmp_path, secret="a-test-secret", base_url="https://example.test")


class TestKeys:
    def test_a_key_never_contains_the_filename(self):
        key = storage.new_key("pdf")
        assert "invoice" not in key
        assert key.endswith(".pdf")

    def test_keys_do_not_repeat(self):
        assert len({storage.new_key("png") for _ in range(200)}) == 200

    def test_a_key_sits_under_one_folder(self):
        assert storage.new_key("txt").startswith("attachments/")


class TestPuttingAndGetting:
    def test_what_goes_in_comes_out(self, store):
        store.put("attachments/aa/one.txt", io.BytesIO(b"hello"), content_type="text/plain")
        with store.open("attachments/aa/one.txt") as handle:
            assert handle.read() == b"hello"

    def test_deleting_removes_it(self, store):
        store.put("attachments/aa/one.txt", io.BytesIO(b"hello"), content_type="text/plain")
        store.delete("attachments/aa/one.txt")
        with pytest.raises(StorageError):
            store.open("attachments/aa/one.txt")

    def test_deleting_something_that_is_gone_is_not_an_error(self, store):
        """The worker may try twice; the second time is a success."""
        store.delete("attachments/aa/never-existed.txt")

    def test_a_key_cannot_climb_out_of_the_folder(self, store):
        with pytest.raises(StorageError):
            store.open("../../../etc/passwd")


class TestSignedLinks:
    def test_the_link_carries_the_key_and_the_name(self, store):
        link = store.download_url("attachments/aa/one.txt", filename="invoice.pdf")
        token = link.rsplit("/", 1)[1]
        assert store.read_token(token) == {
            "key": "attachments/aa/one.txt",
            "filename": "invoice.pdf",
        }

    def test_the_link_is_not_the_key(self, store):
        """Somebody reading the address bar learns nothing about storage."""
        link = store.download_url("attachments/aa/secret-key", filename="invoice.pdf")
        assert "secret-key" not in link
        assert "invoice.pdf" not in link

    def test_an_edited_link_is_refused(self, store):
        link = store.download_url("attachments/aa/one.txt", filename="one.txt")
        token = link.rsplit("/", 1)[1]
        with pytest.raises(StorageError):
            store.read_token(token[:-4] + "aaaa")

    def test_a_link_signed_with_another_secret_is_refused(self, store, tmp_path):
        other = LocalStorage(tmp_path, secret="a-different-secret")
        token = other.download_url("attachments/aa/one.txt", filename="one.txt").rsplit("/", 1)[1]
        with pytest.raises(StorageError, match="not valid"):
            store.read_token(token)

    def test_a_link_expires(self, store):
        """The timestamp in these has one-second resolution, hence the wait."""
        link = store.download_url("attachments/aa/one.txt", filename="one.txt")
        token = link.rsplit("/", 1)[1]
        assert store.read_token(token, seconds=60)["filename"] == "one.txt"

        time.sleep(1.2)
        with pytest.raises(StorageError, match="expired"):
            store.read_token(token, seconds=0)

    def test_five_minutes_is_the_default(self):
        assert storage.LINK_SECONDS == 300


class TestChoosingTheBackEnd:
    def test_local_by_default(self, tmp_path):
        built = storage.build(_config(tmp_path, "local"))
        assert isinstance(built, LocalStorage)

    def test_spaces_when_asked(self, tmp_path, monkeypatch):
        """Built, not called: the credentials here are not real."""
        built = storage.build(_config(tmp_path, "spaces"))
        assert isinstance(built, storage.SpacesStorage)
        assert built.bucket == "astra-test"

    def test_both_answer_the_same_three_questions(self):
        for name in ("put", "download_url", "delete", "open"):
            assert callable(getattr(LocalStorage, name))
            assert callable(getattr(storage.SpacesStorage, name))


class _Config:
    pass


def _config(tmp_path, backend: str):
    config = _Config()
    config.STORAGE_BACKEND = backend
    config.LOCAL_STORAGE_DIR = str(tmp_path)
    config.SECRET_KEY = "a-test-secret"
    config.APP_BASE_URL = "https://example.test"
    config.SPACES_REGION = "ams3"
    config.SPACES_ENDPOINT = "https://ams3.digitaloceanspaces.com"
    config.SPACES_BUCKET = "astra-test"
    config.SPACES_KEY = "not-a-real-key"
    config.SPACES_SECRET = "not-a-real-secret"
    return config
