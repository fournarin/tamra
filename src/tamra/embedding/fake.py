"""A deterministic provider, for tests and for the contract's own sake.

Not a mock. It runs the same prefix, normalisation, and width logic the real
provider does, so a test can exercise the write path without a 220 MB download
on every run — and so the protocol has a second implementation, which is the
only way to find out whether it is a protocol or a description of one class.
"""

import hashlib
from collections.abc import Sequence

from tamra.embedding.base import Vector, check_width, normalise


class FakeProvider:
    """Vectors derived from a digest of the text. Stable across processes."""

    def __init__(
        self,
        *,
        dimensions: int,
        query_prefix: str = "",
        passage_prefix: str = "",
        scale: float = 1.0,
        max_input_tokens: int = 128,
    ) -> None:
        self._dimensions = dimensions
        self._query_prefix = query_prefix
        self._passage_prefix = passage_prefix
        self._scale = scale
        self._max_input_tokens = max_input_tokens
        #: Exactly what reached the model, so a test can see which prefix was
        #: applied rather than infer it from a vector.
        self.seen: list[str] = []
        self.batch_sizes: list[int] = []

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def profile(self) -> str:
        return f"fake/{self._dimensions}/test"

    @property
    def max_input_tokens(self) -> int:
        return self._max_input_tokens

    def embed_passages(self, texts: Sequence[str]) -> list[Vector]:
        self.batch_sizes.append(len(texts))
        return [self._embed(self._passage_prefix + text) for text in texts]

    def embed_query(self, text: str) -> Vector:
        return self._embed(self._query_prefix + text)

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def check_width(self, *, expected: int) -> None:
        check_width(self, expected=expected)

    def _embed(self, text: str) -> Vector:
        self.seen.append(text)
        digest = hashlib.sha256(text.encode()).digest()
        raw = [
            # Centred on zero so the vectors point in different directions
            # rather than crowding one octant, which would make every cosine
            # similarity high and hide a ranking bug.
            (digest[index % len(digest)] - 127.5) * self._scale
            for index in range(self._dimensions)
        ]
        return normalise(raw)


__all__ = ["FakeProvider"]
