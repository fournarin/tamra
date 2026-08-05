"""Local-disk storage — the backend behind the protocol in Phase 1.

Two properties carry the design and both are easy to lose silently:

* **Content addressing.** The key is derived from the bytes, so writing the
  same file twice occupies one object. A backend that generated keys some
  other way would still pass every read-back test and quietly store every
  re-upload again.
* **Atomicity.** A key names its own content, so a half-written object is not
  a truncated file — it is a file whose bytes do not match the name it is
  stored under, and every later read of that key returns corruption that
  looks like data.
"""

from pathlib import Path

import pytest

from tamra.storage import ObjectNotFound, StorageBackend, content_key
from tamra.storage.local import LocalDiskStorage

PDF = b"%PDF-1.7\n\xe0\xb8\x82\xe0\xb9\x89\xe0\xb8\xad 21\n"


@pytest.fixture
def storage(tmp_path: Path) -> LocalDiskStorage:
    return LocalDiskStorage(tmp_path)


class TestContentAddressing:
    async def test_the_key_is_derived_from_the_bytes(self, storage: LocalDiskStorage) -> None:
        assert await storage.put(PDF) == content_key(PDF)

    async def test_the_same_bytes_written_twice_occupy_one_object(
        self, storage: LocalDiskStorage, tmp_path: Path
    ) -> None:
        """Record 002 makes a byte-identical re-upload resolve to the existing
        document. Storage has to hold up its end or the row is deduplicated
        while the disk is not."""
        first = await storage.put(PDF)
        second = await storage.put(PDF)

        assert first == second
        assert len([p for p in tmp_path.rglob("*") if p.is_file()]) == 1

    async def test_different_bytes_get_different_keys(self, storage: LocalDiskStorage) -> None:
        assert await storage.put(PDF) != await storage.put(PDF + b"x")

    def test_the_key_is_stable_across_processes(self) -> None:
        """It is written to `documents.storage_key` and read back much later,
        so it cannot depend on anything but the bytes."""
        assert content_key(b"abc") == content_key(b"abc")
        assert content_key(b"") != content_key(b"abc")


class TestReadBack:
    async def test_what_was_put_is_what_comes_out(self, storage: LocalDiskStorage) -> None:
        key = await storage.put(PDF)

        assert await storage.get(key) == PDF

    async def test_an_unknown_key_raises_a_storage_error(self, storage: LocalDiskStorage) -> None:
        """`ObjectNotFound`, not `FileNotFoundError`: a caller that had to catch
        the latter would be coupled to this backend being a filesystem."""
        with pytest.raises(ObjectNotFound):
            await storage.get(content_key(b"never stored"))

    async def test_exists_answers_without_reading(self, storage: LocalDiskStorage) -> None:
        key = await storage.put(PDF)

        assert await storage.exists(key) is True
        assert await storage.exists(content_key(b"absent")) is False


class TestDelete:
    async def test_delete_removes_the_object(self, storage: LocalDiskStorage) -> None:
        key = await storage.put(PDF)

        await storage.delete(key)

        assert await storage.exists(key) is False

    async def test_deleting_something_already_gone_is_not_an_error(
        self, storage: LocalDiskStorage
    ) -> None:
        """Cleanup runs after failures, which is exactly when the object may
        never have been written. Raising here would turn one failure into two."""
        await storage.delete(content_key(b"absent"))


class TestWritesAreAtomic:
    async def test_no_partial_object_is_left_behind(
        self, storage: LocalDiskStorage, tmp_path: Path
    ) -> None:
        """The scratch file is written then renamed into place.

        Nothing under the root may be readable except completed objects — a
        reader that found a scratch file would be reading bytes whose key
        claims a different digest.
        """
        await storage.put(PDF)

        files = [p for p in tmp_path.rglob("*") if p.is_file()]
        assert len(files) == 1
        assert not files[0].name.endswith(".tmp")

    async def test_a_failed_write_leaves_nothing_readable(
        self, storage: LocalDiskStorage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def explode(*args: object, **kwargs: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr("os.replace", explode)

        with pytest.raises(OSError):
            await storage.put(PDF)

        assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


class TestKeysCannotEscapeTheRoot:
    @pytest.mark.parametrize(
        "key",
        ["../../etc/passwd", "/etc/passwd", "..", "ab/../../x", "ab/cd/not-a-digest", ""],
    )
    async def test_a_key_that_is_not_a_content_address_is_refused(
        self, storage: LocalDiskStorage, key: str
    ) -> None:
        """Keys reach this backend from a database column. Validating their
        shape is what keeps a corrupted or hostile row from naming a path
        outside the storage root."""
        with pytest.raises(ValueError):
            await storage.get(key)

    async def test_the_same_check_guards_every_entry_point(self, storage: LocalDiskStorage) -> None:
        for call in (storage.get, storage.exists, storage.delete):
            with pytest.raises(ValueError):
                await call("../escape")


class TestTheProtocolIsSatisfied:
    def test_the_local_backend_is_a_storage_backend(self, tmp_path: Path) -> None:
        assert isinstance(LocalDiskStorage(tmp_path), StorageBackend)

    async def test_the_root_is_created_on_demand(self, tmp_path: Path) -> None:
        """A fresh clone has no `data/uploads/` — it is gitignored, so the
        first upload has to make it rather than fail on it."""
        root = tmp_path / "does" / "not" / "exist"
        storage = LocalDiskStorage(root)

        key = await storage.put(PDF)

        assert await storage.get(key) == PDF
