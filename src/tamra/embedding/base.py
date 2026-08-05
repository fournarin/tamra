"""The embedding contract — design record 009.

Two properties here exist because measuring the model contradicted what this
repository asserted about it.

**Vectors are normalised on the way in.** The default model returns norms
between 3.3 and 5.4, not one. `vector_cosine_ops` divides by them so ranking is
correct today; the cost lands on whoever later switches to `vector_ip_ops` for
speed, which is correct only on unit vectors and otherwise ranks by magnitude
with nothing to show for it.

**Queries and passages go through different methods.** E5 profiles require
`query:` and `passage:` prefixes and degrade without them. Prefixing one side
and not the other returns worse results and raises nothing — the same failure
record 005 pinned for the segmenter, one layer along. There is no third way to
reach the model.
"""

import math
from collections.abc import Iterable, Iterator, Sequence
from typing import Protocol, runtime_checkable

Vector = list[float]


class EmbeddingError(Exception):
    """Base, so callers never catch a provider library's own exceptions."""


class DimensionMismatch(EmbeddingError):
    """The provider's width is not the width the column was built for."""


def normalise(vector: Sequence[float]) -> Vector:
    """Scale to unit length.

    A zero vector raises rather than dividing: the alternative is a row of NaNs,
    and NaN comparisons in an index produce an ordering nobody can reason about.
    """
    norm = math.sqrt(sum(component * component for component in vector))
    if norm == 0.0:
        raise ValueError("cannot normalise a zero vector")
    return [component / norm for component in vector]


@runtime_checkable
class EmbeddingProvider(Protocol):
    """A model, its prefixes, and the width it emits.

    Record 001 keeps a hosted backend one configuration change away, which is
    only true while nothing imports a concrete provider.
    """

    @property
    def dimensions(self) -> int: ...

    @property
    def profile(self) -> str:
        """`model/dimensions/runtime`, recorded on every document.

        The runtime belongs in it: `fastembed` 0.8.0 changed CLS pooling to mean
        pooling, so the same model and the same code produce different vectors
        across a version bump.
        """
        ...

    def embed_passages(self, texts: Sequence[str]) -> list[Vector]:
        """Embed text being indexed. Applies the passage prefix, if any."""
        ...

    def embed_query(self, text: str) -> Vector:
        """Embed a question. Applies the query prefix, if any."""
        ...

    def count_tokens(self, text: str) -> int:
        """Tokens as *this model* counts them.

        What record 008 denominates the chunk budget in. A count from anything
        else cannot answer the only question that matters at ingest — whether
        the model saw the whole chunk.
        """
        ...

    @property
    def max_input_tokens(self) -> int:
        """Past this the model truncates, silently.

        Record 009 makes the child budget the smaller of this and record 002's
        target: the default profile stops at 128, well under the 300 that
        record carried before any model was chosen.
        """
        ...

    def check_width(self, *, expected: int) -> None: ...


def check_width(provider: EmbeddingProvider, *, expected: int) -> None:
    """Refuse a provider whose width is not the column's.

    pgvector rejects a wrong-width vector too, but at the far end of a batch,
    with an error naming a row rather than the profile that produced it, and
    with part of the document already written.
    """
    if provider.dimensions != expected:
        raise DimensionMismatch(
            f"provider {provider.profile} emits {provider.dimensions} dimensions, "
            f"but chunks.embedding is {expected} wide; "
            f"changing profile is a migration and a full re-embed (record 009)"
        )


def embed_in_batches(
    provider: EmbeddingProvider, texts: Iterable[str], *, batch_size: int = 32
) -> Iterator[Vector]:
    """Embed a stream of passages without holding all of them as vectors.

    A four-hundred-page regulation produces thousands of children. Yielding per
    batch keeps the peak at one batch of vectors rather than the document's
    worth, which is the difference between ingestion that survives a large
    upload and ingestion that is fine until someone uploads one.
    """
    batch: list[str] = []
    for text in texts:
        batch.append(text)
        if len(batch) == batch_size:
            yield from provider.embed_passages(batch)
            batch = []
    if batch:
        yield from provider.embed_passages(batch)


__all__ = [
    "DimensionMismatch",
    "EmbeddingError",
    "EmbeddingProvider",
    "Vector",
    "check_width",
    "embed_in_batches",
    "normalise",
]
