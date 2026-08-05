"""Object storage for uploaded originals and extracted-text artifacts.

Import `StorageBackend` for the type and `get_storage()` for an instance.
Nothing outside this package names a concrete backend — record 001 defers the
decision about a second one, and that deferral is only worth something while
the choice is still a configuration change.
"""

from functools import lru_cache

from tamra.core.config import get_settings
from tamra.storage.base import (
    ObjectNotFound,
    StorageBackend,
    StorageError,
    content_key,
    validate_key,
)


@lru_cache
def get_storage() -> StorageBackend:
    """The configured backend.

    Returns the protocol, not the class, so a caller cannot accidentally depend
    on which one it got.
    """
    from tamra.storage.local import LocalDiskStorage

    return LocalDiskStorage(get_settings().storage_path)


__all__ = [
    "ObjectNotFound",
    "StorageBackend",
    "StorageError",
    "content_key",
    "get_storage",
    "validate_key",
]
