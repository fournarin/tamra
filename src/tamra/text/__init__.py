"""Text preprocessing shared by ingest and query.

Owned by neither side on purpose — see :mod:`tamra.text.preprocess`.
"""

from tamra.text.preprocess import (
    SEGMENTER_VERSION,
    normalise,
    segment,
    to_lexeme_source,
    to_search_terms,
)

__all__ = [
    "SEGMENTER_VERSION",
    "normalise",
    "segment",
    "to_lexeme_source",
    "to_search_terms",
]
