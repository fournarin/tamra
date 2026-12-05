"""Embedding: the dense half of hybrid retrieval.

Import `EmbeddingProvider` for the type and `get_provider()` for an instance.
Nothing outside this package names a concrete provider — record 001 keeps a
hosted backend one configuration change away, and that is only true while the
choice stays behind the protocol.
"""

from functools import lru_cache

from tamra.core.config import get_settings
from tamra.embedding.base import (
    DimensionMismatch,
    EmbeddingError,
    EmbeddingProvider,
    Vector,
    check_width,
    embed_in_batches,
    normalise,
)


@lru_cache
def get_provider() -> EmbeddingProvider:
    """The configured provider, loaded once.

    Imported inside the function because constructing the real one downloads and
    opens a model: importing this package must stay free for anything that only
    wants the protocol.
    """
    from tamra.embedding.fastembed import FastEmbedProvider

    settings = get_settings()
    return FastEmbedProvider(
        model=settings.embedding_model, cache_dir=str(settings.model_cache_dir)
    )


__all__ = [
    "DimensionMismatch",
    "EmbeddingError",
    "EmbeddingProvider",
    "Vector",
    "check_width",
    "embed_in_batches",
    "get_provider",
    "normalise",
]
