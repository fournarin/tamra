"""The `VectorStore` protocol and its pgvector implementation — records 001 and 012.

Fusion and the gates read :class:`Hit` objects and never SQL, so a second
backend is a new class here rather than a change anywhere else.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import Chunk, Document, DocumentStatus

LexicalMode = Literal["or", "and"]


@dataclass(frozen=True)
class Hit:
    """One retrieved child chunk, as a retriever returned it."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    parent_id: uuid.UUID
    text: str
    char_start: int
    char_end: int
    page_from: int | None
    page_to: int | None
    #: Cosine similarity to the query, on every hit whichever retriever found
    #: it — the score Gate 1 reads (record 012).
    cosine: float
    #: ``ts_rank_cd`` for lexical hits; ``None`` for dense ones.
    lexical_score: float | None = None


class VectorStore(Protocol):
    async def dense(self, vector: Sequence[float], *, limit: int) -> list[Hit]: ...

    async def lexical(
        self, terms: Sequence[str], vector: Sequence[float], *, limit: int, mode: LexicalMode
    ) -> list[Hit]: ...

    async def documents_in_scope(self) -> int: ...


def to_tsquery_text(terms: Sequence[str], mode: LexicalMode) -> str:
    """Quote each term as a single lexeme and join them.

    Quoting keeps a term that contains tsquery syntax — ``&``, ``|``, ``:`` —
    from being parsed as an operator, and keeps a composite such as ``ข้อ21``
    whole (record 006).
    """
    joiner = " | " if mode == "or" else " & "
    quoted = ["'" + term.replace("\\", "\\\\").replace("'", "''") + "'" for term in terms]
    return joiner.join(quoted)


class PgVectorStore:
    """Children of ``ready`` documents only — record 011's visibility rule."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _columns(self, vector: Sequence[float]):  # type: ignore[no-untyped-def]
        distance = Chunk.embedding.cosine_distance(list(vector))
        return distance, (
            Chunk.id,
            Chunk.document_id,
            Document.title,
            Chunk.parent_id,
            Chunk.text,
            Chunk.char_start,
            Chunk.char_end,
            Chunk.page_from,
            Chunk.page_to,
            (1 - distance).label("cosine"),
        )

    def _visible(self) -> tuple[ColumnElement[bool], ...]:
        return (
            Chunk.parent_id.is_not(None),
            Chunk.embedding.is_not(None),
            Document.status == DocumentStatus.READY,
        )

    async def dense(self, vector: Sequence[float], *, limit: int) -> list[Hit]:
        # HNSW returns at most ef_search rows (default 40); asked for 50, it
        # would silently return 40.
        await self._session.execute(
            select(func.set_config("hnsw.ef_search", str(max(limit * 2, 40)), True))
        )
        distance, columns = self._columns(vector)
        rows = (
            await self._session.execute(
                select(*columns)
                .join(Document, Document.id == Chunk.document_id)
                .where(*self._visible())
                .order_by(distance, Chunk.id)
                .limit(limit)
            )
        ).all()
        return [_hit(row) for row in rows]

    async def lexical(
        self, terms: Sequence[str], vector: Sequence[float], *, limit: int, mode: LexicalMode
    ) -> list[Hit]:
        if not terms:
            return []
        query = func.to_tsquery("simple", to_tsquery_text(terms, mode))
        rank = func.ts_rank_cd(Chunk.tsv, query)
        _, columns = self._columns(vector)
        rows = (
            await self._session.execute(
                select(*columns, rank.label("lexical_score"))
                .join(Document, Document.id == Chunk.document_id)
                .where(*self._visible(), Chunk.tsv.op("@@")(query))
                .order_by(rank.desc(), Chunk.id)
                .limit(limit)
            )
        ).all()
        return [_hit(row, lexical=float(row.lexical_score)) for row in rows]

    async def documents_in_scope(self) -> int:
        count = await self._session.scalar(
            select(func.count()).select_from(Document).where(Document.status == "ready")
        )
        return int(count or 0)


def _hit(row: object, *, lexical: float | None = None) -> Hit:
    r = row  # a SQLAlchemy Row; attribute access by label
    return Hit(
        chunk_id=r.id,  # type: ignore[attr-defined]
        document_id=r.document_id,  # type: ignore[attr-defined]
        document_title=r.title,  # type: ignore[attr-defined]
        parent_id=r.parent_id,  # type: ignore[attr-defined]
        text=r.text,  # type: ignore[attr-defined]
        char_start=r.char_start,  # type: ignore[attr-defined]
        char_end=r.char_end,  # type: ignore[attr-defined]
        page_from=r.page_from,  # type: ignore[attr-defined]
        page_to=r.page_to,  # type: ignore[attr-defined]
        cosine=float(r.cosine),  # type: ignore[attr-defined]
        lexical_score=lexical,
    )


__all__ = ["Hit", "LexicalMode", "PgVectorStore", "VectorStore", "to_tsquery_text"]
