"""Local-disk storage.

The default backend, and the reason the quickstart needs no object store
running. Blocking file I/O runs in a worker thread: the API is async end to end
(record 001), and a multi-megabyte read on the event loop stalls every other
request in the process, including the health probes.
"""

import asyncio
import os
import tempfile
from pathlib import Path

from tamra.storage.base import ObjectNotFound, content_key, validate_key


class LocalDiskStorage:
    """Objects under a root directory, one file per content address."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        return self._root / validate_key(key)

    async def put(self, data: bytes) -> str:
        key = content_key(data)
        await asyncio.to_thread(self._write, key, data)
        return key

    async def get(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread(self._path(key).read_bytes)
        except FileNotFoundError as exc:
            # Not `FileNotFoundError`: a caller catching that would be coupled
            # to this backend being a filesystem, which is the coupling the
            # protocol exists to prevent.
            raise ObjectNotFound(key) from exc

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    def _write(self, key: str, data: bytes) -> None:
        path = self._path(key)
        if path.exists():
            # Content-addressed, so the bytes on disk are these bytes. Rewriting
            # them would be work that can only introduce a window where the
            # object is incomplete.
            return

        path.parent.mkdir(parents=True, exist_ok=True)

        # Written to a scratch file in the destination directory and renamed
        # into place, because `os.replace` is atomic within a filesystem. A key
        # names its own digest, so a half-written object is not a truncated
        # file — it is a file whose contents do not match the name it is stored
        # under, and every later read of that key returns corruption that looks
        # like data.
        descriptor, scratch = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(scratch, path)
        except BaseException:
            Path(scratch).unlink(missing_ok=True)
            raise


__all__ = ["LocalDiskStorage"]
