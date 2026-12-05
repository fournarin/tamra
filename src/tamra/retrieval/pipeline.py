"""Hybrid retrieval, fusion, and Gate 1 — records 003 and 012.

``query → preprocess → dense ∥ lexical → RRF → Gate 1``

Gate 1 reads cosine similarity, not the RRF score: an RRF score is computed
from ranks alone and is ``2/61`` for any query both retrievers agree on,
answerable or not. A floor on it would be a top-*k* cutoff in disguise.
"""

import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from pythainlp.corpus import thai_stopwords

from tamra.embedding import EmbeddingProvider
from tamra.retrieval.store import Hit, LexicalMode, VectorStore
from tamra.text.preprocess import normalise, segment, to_search_terms


@dataclass(frozen=True)
class RetrievalSettings:
    dense_limit: int = 50
    lexical_limit: int = 50
    fused_limit: int = 20
    rrf_k: int = 60
    lexical_mode: LexicalMode = "or"
    #: The configured default comes from record 017's sweep.
    floor: float = 0.65


@dataclass(frozen=True)
class PreparedQuery:
    original: str
    normalised: str
    tokens: tuple[str, ...]
    #: What the lexical half actually searched for, after the stoplist.
    terms: tuple[str, ...]
    #: Removed by the stoplist — a new way for a query to lose a word, so shown.
    stopped: tuple[str, ...]


@dataclass(frozen=True)
class Candidate:
    hit: Hit
    rrf: float
    dense_rank: int | None
    lexical_rank: int | None


@dataclass(frozen=True)
class Retrieval:
    query: PreparedQuery
    candidates: list[Candidate]
    documents_in_scope: int
    passed: bool
    best_cosine: float | None
    settings: RetrievalSettings
    counts: dict[str, int] = field(default_factory=dict)
    timings_ms: dict[str, float] = field(default_factory=dict)

    def report(self) -> dict[str, Any]:
        """The retrieval report attached to every answer (records 003, 012)."""
        by_cosine = sorted(self.candidates, key=lambda c: c.hit.cosine, reverse=True)
        return {
            "query": {
                "original": self.query.original,
                "normalised": self.query.normalised,
                "tokens": list(self.query.tokens),
                "terms": list(self.query.terms),
                "stopped": list(self.query.stopped),
            },
            "documents_in_scope": self.documents_in_scope,
            "gate_1": {
                "passed": self.passed,
                "floor": self.settings.floor,
                "best_cosine": self.best_cosine,
                "score": "cosine",
            },
            "candidates": [_describe(c, rank) for rank, c in enumerate(self.candidates[:8], 1)],
            "near_misses": [_describe(c, None) for c in by_cosine[:5]],
            "counts": self.counts,
            "settings": {
                "rrf_k": self.settings.rrf_k,
                "lexical_mode": self.settings.lexical_mode,
                "dense_limit": self.settings.dense_limit,
                "lexical_limit": self.settings.lexical_limit,
                "fused_limit": self.settings.fused_limit,
            },
            "timings_ms": self.timings_ms,
        }


def _describe(candidate: Candidate, rank: int | None) -> dict[str, Any]:
    hit = candidate.hit
    return {
        "rank": rank,
        "chunk_id": str(hit.chunk_id),
        "document_id": str(hit.document_id),
        "document_title": hit.document_title,
        "page_from": hit.page_from,
        "char_start": hit.char_start,
        "char_end": hit.char_end,
        "cosine": round(hit.cosine, 4),
        "rrf": round(candidate.rrf, 5),
        "dense_rank": candidate.dense_rank,
        "lexical_rank": candidate.lexical_rank,
        "excerpt": hit.text[:160],
    }


@lru_cache
def _stopwords() -> frozenset[str]:
    return frozenset(thai_stopwords())


def prepare(question: str) -> PreparedQuery:
    """Preprocess through the one shared entry point (record 005), then stoplist.

    The stoplist chooses which of the query's tokens to search for; it does not
    change how anything is tokenised, so the index and the query still agree.
    """
    tokens = segment(question)
    terms = to_search_terms(question)
    searchable = [t for t in terms if any(ch.isalnum() for ch in t)]
    kept = tuple(t for t in searchable if t not in _stopwords())
    stopped = tuple(t for t in searchable if t in _stopwords())
    # A question made only of stopwords still searches for something.
    return PreparedQuery(
        original=question,
        normalised=normalise(question),
        tokens=tokens,
        terms=kept or tuple(searchable),
        stopped=stopped if kept else (),
    )


def fuse(dense: Sequence[Hit], lexical: Sequence[Hit], *, k: int, limit: int) -> list[Candidate]:
    """Reciprocal rank fusion: ``Σ 1 / (k + rank)``, ties broken by chunk id."""
    hits: dict[uuid.UUID, Hit] = {}
    dense_rank: dict[uuid.UUID, int] = {}
    lexical_rank: dict[uuid.UUID, int] = {}
    for rank, hit in enumerate(dense, 1):
        hits.setdefault(hit.chunk_id, hit)
        dense_rank[hit.chunk_id] = rank
    for rank, hit in enumerate(lexical, 1):
        hits.setdefault(hit.chunk_id, hit)
        lexical_rank[hit.chunk_id] = rank

    fused = [
        Candidate(
            hit=hit,
            rrf=sum(1 / (k + r) for r in (dense_rank.get(cid), lexical_rank.get(cid)) if r),
            dense_rank=dense_rank.get(cid),
            lexical_rank=lexical_rank.get(cid),
        )
        for cid, hit in hits.items()
    ]
    fused.sort(key=lambda c: (-c.rrf, str(c.hit.chunk_id)))
    return fused[:limit]


def gate_one(candidates: Sequence[Candidate], floor: float) -> tuple[bool, float | None]:
    """Pass when the best cosine among the fused candidates reaches the floor.

    The gate decides whether to answer; it does not filter the evidence
    (record 012).
    """
    if not candidates:
        return False, None
    best = max(c.hit.cosine for c in candidates)
    return best >= floor, best


async def retrieve(
    question: str,
    *,
    store: VectorStore,
    provider: EmbeddingProvider,
    settings: RetrievalSettings,
) -> Retrieval:
    started = time.perf_counter()
    query = prepare(question)
    vector = provider.embed_query(question)
    embedded = time.perf_counter()

    dense = await store.dense(vector, limit=settings.dense_limit)
    lexical = await store.lexical(
        query.terms, vector, limit=settings.lexical_limit, mode=settings.lexical_mode
    )
    scope = await store.documents_in_scope()
    searched = time.perf_counter()

    candidates = fuse(dense, lexical, k=settings.rrf_k, limit=settings.fused_limit)
    passed, best = gate_one(candidates, settings.floor)
    return Retrieval(
        query=query,
        candidates=candidates,
        documents_in_scope=scope,
        passed=passed,
        best_cosine=best,
        settings=settings,
        counts={"dense": len(dense), "lexical": len(lexical), "fused": len(candidates)},
        timings_ms={
            "embed": round((embedded - started) * 1000, 1),
            "search": round((searched - embedded) * 1000, 1),
        },
    )


__all__ = [
    "Candidate",
    "PreparedQuery",
    "Retrieval",
    "RetrievalSettings",
    "fuse",
    "gate_one",
    "prepare",
    "retrieve",
]
