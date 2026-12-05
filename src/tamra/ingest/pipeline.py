"""Ingestion as a resumable state machine — design records 002 and 011.

``pending → parsing → chunking → embedding → indexing → ready | failed``

Every stage commits what the next one needs before the job row moves on, so a
worker that dies at any point leaves a database the next attempt can start
from. Resume is therefore not a mode: :func:`run_job` always starts from
whatever ``state`` says, and each stage is written to be safe to re-enter.

Nothing here imports arq. The worker translates :class:`RetryLater` into the
queue's own retry, and the evaluation harness runs jobs inline through the same
function — one path, whichever caller.
"""

import asyncio
import bisect
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tamra.db.models import (
    EMBEDDING_DIMENSIONS,
    TERMINAL_STATES,
    Chunk,
    Document,
    DocumentStatus,
    ErrorKind,
    IngestJob,
    JobState,
)
from tamra.embedding import DimensionMismatch, EmbeddingError, EmbeddingProvider
from tamra.ingest.chunk import chunk as cut
from tamra.ingest.parse import (
    PARSER_VERSION,
    TEXT_MIMES,
    NoExtractableText,
    ParsedDocument,
    ParseError,
    parse,
)
from tamra.storage import ObjectNotFound, StorageBackend, StorageError
from tamra.text.preprocess import SEGMENTER_VERSION, to_lexeme_source

#: Record 002's targets. Record 009 caps the child budget at the model's input
#: limit, so the effective child budget is the smaller of this and that.
PARENT_TOKENS = 1200
CHILD_TARGET_TOKENS = 300

EMBED_BATCH = 32
MAX_ATTEMPTS = 5


class RetryLater(Exception):
    """The job hit a transient error and should run again after ``delay`` seconds."""

    def __init__(self, delay: float, reason: str) -> None:
        super().__init__(reason)
        self.delay = delay
        self.reason = reason


class IncompleteIndex(Exception):
    """Indexing found children without vectors — a bug, never a retry."""


def classify(exc: BaseException) -> ErrorKind:
    """Decide whether an error is worth retrying — record 011.

    An exception nobody classified is a bug, and retrying a bug is the
    ninety-second error message record 002 set out to avoid, so the default is
    permanent.
    """
    if isinstance(exc, ParseError | DimensionMismatch | ObjectNotFound | IncompleteIndex):
        return ErrorKind.PERMANENT
    if isinstance(
        exc,
        StorageError
        | EmbeddingError
        | OperationalError
        | InterfaceError
        | TimeoutError
        | ConnectionError
        | OSError,
    ):
        return ErrorKind.TRANSIENT
    return ErrorKind.PERMANENT


def backoff(attempt: int) -> float:
    return float(min(2**attempt, 60))


def lock_key(job_id: uuid.UUID) -> int:
    """A signed 64-bit advisory-lock key derived from the job id."""
    return int.from_bytes(job_id.bytes[:8], "big", signed=True)


async def run_job(
    job_id: uuid.UUID,
    *,
    engine: AsyncEngine,
    storage: StorageBackend,
    provider: EmbeddingProvider,
) -> JobState | None:
    """Advance one job as far as it will go.

    Returns the state it ended in, or ``None`` if another worker holds the job.
    Raises :class:`RetryLater` after recording a transient failure.
    """
    async with engine.connect() as raw:
        # Autocommit, so holding the lock for minutes does not also hold a
        # transaction open for minutes.
        lock = await raw.execution_options(isolation_level="AUTOCOMMIT")
        if not await lock.scalar(select(func.pg_try_advisory_lock(lock_key(job_id)))):
            return None
        try:
            maker = async_sessionmaker(engine, expire_on_commit=False)
            return await _run(job_id, maker, storage, provider)
        finally:
            await lock.execute(select(func.pg_advisory_unlock(lock_key(job_id))))


async def _run(
    job_id: uuid.UUID,
    maker: async_sessionmaker[AsyncSession],
    storage: StorageBackend,
    provider: EmbeddingProvider,
) -> JobState | None:
    async with maker() as session:
        job = await session.get(IngestJob, job_id)
        if job is None:
            return None
        if job.state in TERMINAL_STATES:
            return JobState(job.state)
        document = await session.get(Document, job.document_id)
        assert document is not None  # FK, cascade on delete

        try:
            if job.started_at is None:
                job.started_at = datetime.now(UTC)
            if job.state == JobState.PENDING:
                _move(job, JobState.PARSING, "parsing", 2)
                await session.commit()
            if job.state == JobState.PARSING:
                await _parse(session, job, document, storage)
            if job.state == JobState.CHUNKING:
                await _chunk(session, job, document, storage, provider)
            if job.state == JobState.EMBEDDING:
                await _embed(session, job, document, provider)
            if job.state == JobState.INDEXING:
                await _index(session, job, document, provider)
            return JobState(job.state)
        except Exception as exc:
            await session.rollback()
            return await _fail_or_retry(session, job_id, exc)


def _move(job: IngestJob, state: JobState, stage: str, progress: int) -> None:
    job.state = state
    job.stage = stage
    job.progress = progress


async def _parse(
    session: AsyncSession, job: IngestJob, document: Document, storage: StorageBackend
) -> None:
    # Re-entry after a crash between the artifact write and the state change:
    # the artifact is content-addressed, so it is the same object either way.
    if document.text_storage_key is None:
        data = await storage.get(document.storage_key)
        parsed = await asyncio.to_thread(parse, data, mime=document.mime)
        document.text_storage_key = await storage.put(parsed.to_artifact().encode())
        document.page_count = parsed.page_count
        document.parser_version = PARSER_VERSION
        title = _title(parsed.text, document.mime)
        if title:
            document.title = title
    _move(job, JobState.CHUNKING, f"{document.page_count} page(s) extracted", 10)
    await session.commit()


async def _chunk(
    session: AsyncSession,
    job: IngestJob,
    document: Document,
    storage: StorageBackend,
    provider: EmbeddingProvider,
) -> None:
    parsed = await load_artifact(storage, document)
    child_budget = min(provider.max_input_tokens, CHILD_TARGET_TOKENS)
    chunked = await asyncio.to_thread(
        cut,
        parsed.text,
        count_tokens=provider.count_tokens,
        parent_tokens=PARENT_TOKENS,
        child_tokens=child_budget,
    )
    if not chunked.children:
        raise NoExtractableText("the extracted text produced no retrievable chunks")

    lexemes = await asyncio.to_thread(lambda: [to_lexeme_source(c.text) for c in chunked.children])

    # Rewritten, never patched: a previous attempt may have written some of
    # them, and offsets from a different chunking are not comparable.
    await session.execute(delete(Chunk).where(Chunk.document_id == document.id))
    starts = [start for start, _ in parsed.pages]

    parents: dict[int, Chunk] = {}
    for piece in chunked.parents:
        row = _row(document.id, piece.ordinal, piece.text, piece.token_count, piece, starts)
        session.add(row)
        parents[piece.ordinal] = row
    await session.flush()

    for piece, lexeme in zip(chunked.children, lexemes, strict=True):
        assert piece.parent_ordinal is not None
        row = _row(document.id, piece.ordinal, piece.text, piece.token_count, piece, starts)
        row.parent_id = parents[piece.parent_ordinal].id
        row.lexeme_source = lexeme
        session.add(row)

    _move(
        job,
        JobState.EMBEDDING,
        f"{len(chunked.parents)} parents, {len(chunked.children)} children",
        20,
    )
    await session.commit()


def _row(
    document_id: uuid.UUID,
    ordinal: int,
    text: str,
    token_count: int,
    piece: object,
    starts: list[int],
) -> Chunk:
    char_start: int = piece.char_start  # type: ignore[attr-defined]
    char_end: int = piece.char_end  # type: ignore[attr-defined]
    return Chunk(
        document_id=document_id,
        ordinal=ordinal,
        text=text,
        token_count=token_count,
        char_start=char_start,
        char_end=char_end,
        page_from=bisect.bisect_right(starts, char_start),
        page_to=bisect.bisect_right(starts, char_end - 1),
    )


async def _embed(
    session: AsyncSession, job: IngestJob, document: Document, provider: EmbeddingProvider
) -> None:
    provider.check_width(expected=EMBEDDING_DIMENSIONS)
    children = (Chunk.document_id == document.id) & Chunk.parent_id.is_not(None)
    total = await session.scalar(select(func.count()).select_from(Chunk).where(children)) or 0
    done = (
        await session.scalar(
            select(func.count()).select_from(Chunk).where(children, Chunk.embedding.is_not(None))
        )
        or 0
    )

    while True:
        # Only what is still missing — the resume rule for the one long stage.
        rows = (
            await session.execute(
                select(Chunk.id, Chunk.text)
                .where(children, Chunk.embedding.is_(None))
                .order_by(Chunk.id)
                .limit(EMBED_BATCH)
            )
        ).all()
        if not rows:
            break
        vectors = await asyncio.to_thread(provider.embed_passages, [r.text for r in rows])
        for row, vector in zip(rows, vectors, strict=True):
            await session.execute(update(Chunk).where(Chunk.id == row.id).values(embedding=vector))
        done += len(rows)
        job.progress = 20 + (75 * done) // max(total, 1)
        job.stage = f"embedded {done}/{total}"
        await session.commit()

    _move(job, JobState.INDEXING, "indexing", 95)
    await session.commit()


async def _index(
    session: AsyncSession, job: IngestJob, document: Document, provider: EmbeddingProvider
) -> None:
    missing = await session.scalar(
        select(func.count())
        .select_from(Chunk)
        .where(
            Chunk.document_id == document.id,
            Chunk.parent_id.is_not(None),
            Chunk.embedding.is_(None),
        )
    )
    if missing:
        raise IncompleteIndex(f"{missing} children have no vector")
    document.status = DocumentStatus.READY
    document.embedding_profile = provider.profile
    document.segmenter_version = SEGMENTER_VERSION
    _move(job, JobState.READY, "ready", 100)
    job.error_kind = None
    job.error_detail = None
    job.finished_at = datetime.now(UTC)
    await session.commit()


async def _fail_or_retry(session: AsyncSession, job_id: uuid.UUID, exc: Exception) -> JobState:
    kind = classify(exc)
    job = await session.get(IngestJob, job_id, populate_existing=True)
    assert job is not None
    job.attempt += 1
    detail = f"{type(exc).__name__}: {exc}"[:2000]
    job.error_kind = kind
    job.error_detail = detail

    if kind is ErrorKind.PERMANENT or job.attempt >= MAX_ATTEMPTS:
        job.state = JobState.FAILED
        job.stage = "failed"
        job.finished_at = datetime.now(UTC)
        document = await session.get(Document, job.document_id, populate_existing=True)
        assert document is not None
        document.status = DocumentStatus.FAILED
        await session.commit()
        return JobState.FAILED

    job.stage = f"retrying after {type(exc).__name__} (attempt {job.attempt})"
    await session.commit()
    raise RetryLater(backoff(job.attempt), detail) from exc


async def load_artifact(storage: StorageBackend, document: Document) -> ParsedDocument:
    if document.text_storage_key is None:
        raise ObjectNotFound("document has not been parsed")
    raw = await storage.get(document.text_storage_key)
    return ParsedDocument.from_artifact(json.loads(raw))


def _title(text: str, mime: str) -> str | None:
    """A Markdown document's first heading, if it opens with one."""
    if mime not in TEXT_MIMES:
        return None
    for line in text.splitlines():
        if line.strip():
            stripped = line.strip()
            return stripped.lstrip("#").strip()[:300] if stripped.startswith("#") else None
    return None


__all__ = [
    "CHILD_TARGET_TOKENS",
    "EMBED_BATCH",
    "MAX_ATTEMPTS",
    "PARENT_TOKENS",
    "IncompleteIndex",
    "RetryLater",
    "backoff",
    "classify",
    "load_artifact",
    "lock_key",
    "run_job",
]
