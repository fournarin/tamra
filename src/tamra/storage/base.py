"""What every storage backend has to provide, and how keys are derived.

Record 001 puts a `StorageBackend` protocol in front of local disk so that a
second backend is a configuration change rather than a refactor — and so the
claim that a dedicated object store is not needed at this size can be tested
later instead of asserted. That is only true while nothing imports the concrete
class; `tests/storage/test_boundary.py` is what keeps it true.

Keys are content addresses. Record 002 makes a byte-identical re-upload resolve
to the existing document row, and deriving the key from the bytes is what makes
storage agree with that rather than quietly keeping a second copy.
"""

import hashlib
import re
from typing import Protocol, runtime_checkable

# Two levels of two hex characters, then the digest. A flat directory of every
# object in the corpus is slow to list and unpleasant to inspect long before it
# is large enough to matter for reads.
_KEY = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{64}$")


class StorageError(Exception):
    """Base for anything a backend raises, so callers never catch `OSError`."""


class ObjectNotFound(StorageError):
    """No object is stored under that key."""


def content_key(data: bytes) -> str:
    """Derive the key an object is stored under from the object itself.

    Backend-independent on purpose: the key goes in `documents.storage_key` and
    has to mean the same thing to whichever backend reads it back.
    """
    digest = hashlib.sha256(data).hexdigest()
    return f"{digest[:2]}/{digest[2:4]}/{digest}"


def validate_key(key: str) -> str:
    """Reject anything that is not a content address.

    Keys arrive from a database column rather than from a caller's literal, so
    a corrupted or hostile row must not be able to name a path outside the
    storage root. Checking the shape is cheaper and harder to get wrong than
    resolving the path and comparing prefixes.
    """
    if not _KEY.match(key):
        raise ValueError(f"not a content-addressed storage key: {key!r}")
    return key


@runtime_checkable
class StorageBackend(Protocol):
    """Uploaded originals and extracted-text artifacts.

    Whole-object reads and writes. Ingestion holds a parsed document in memory
    already, and citation resolution reads one artifact and slices it, so
    nothing in Phase 1 streams — a large enough corpus makes that a real cost,
    and the protocol is where the change would go.
    """

    async def put(self, data: bytes) -> str:
        """Store `data` and return its key. Storing the same bytes twice is one
        object and returns the same key both times."""
        ...

    async def get(self, key: str) -> bytes:
        """Return the object, or raise `ObjectNotFound`."""
        ...

    async def delete(self, key: str) -> None:
        """Remove the object. Deleting one that is not there is not an error —
        cleanup runs after failures, which is when it may never have been
        written."""
        ...

    async def exists(self, key: str) -> bool: ...


__all__ = [
    "ObjectNotFound",
    "StorageBackend",
    "StorageError",
    "content_key",
    "validate_key",
]
