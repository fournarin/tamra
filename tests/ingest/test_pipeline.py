"""The ingestion state machine — records 002 and 011.

Every test commits, because the pipeline opens its own sessions; `db_engine`
truncates afterwards. The failure and resume paths outnumber the happy one on
purpose: a pipeline that indexes a clean file is the easy half.
"""

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from tamra.db.models import Chunk, Document, IngestJob
from tamra.embedding.fake import FakeProvider
from tamra.ingest import pipeline
from tamra.ingest.pipeline import MAX_ATTEMPTS, RetryLater, classify, lock_key, run_job
from tamra.ingest.service import EmptyUpload, submit
from tamra.storage.local import LocalDiskStorage

REGULATION = "\n\n".join(
    ["# ข้อบังคับทดสอบ ว่าด้วยการศึกษา", "## หมวด 1 บททั่วไป"]
    + [f"ข้อ {n} นักศึกษาต้องปฏิบัติตาม ระเบียบ ข้อ {n} " + "เนื้อหา ทดสอบ " * 30 for n in range(1, 41)]
).encode()


class Killed(BaseException):
    """Stands in for SIGKILL: not an Exception, so nothing in the pipeline catches it."""


class KillAfter(FakeProvider):
    def __init__(self, batches: int) -> None:
        super().__init__(dimensions=384)
        self._left = batches

    def embed_passages(self, texts):  # type: ignore[no-untyped-def]
        if self._left == 0:
            raise Killed
        self._left -= 1
        return super().embed_passages(texts)


class Unreachable(FakeProvider):
    def embed_passages(self, texts):  # type: ignore[no-untyped-def]
        raise ConnectionError("embedding backend unreachable")


class Buggy(FakeProvider):
    def embed_passages(self, texts):  # type: ignore[no-untyped-def]
        raise KeyError("a bug, not an outage")


@pytest.fixture
def storage(tmp_path: Path) -> LocalDiskStorage:
    return LocalDiskStorage(tmp_path)


async def _submit(
    engine: AsyncEngine,
    storage: LocalDiskStorage,
    data: bytes = REGULATION,
    mime: str = "text/markdown",
) -> uuid.UUID:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        result = await submit(session, storage, data=data, filename="reg.md", mime=mime)
        assert result.job is not None
        return result.job.id


async def _state(engine: AsyncEngine, job_id: uuid.UUID) -> tuple[IngestJob, Document]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        job = await session.get(IngestJob, job_id)
        assert job is not None
        document = await session.get(Document, job.document_id)
        assert document is not None
        return job, document


async def _count(engine: AsyncEngine, *where: object) -> int:
    async with engine.connect() as conn:
        return int(await conn.scalar(select(func.count()).select_from(Chunk).where(*where)) or 0)


async def test_a_clean_document_reaches_ready(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)

    assert (
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384)
        )
        == "ready"
    )

    job, document = await _state(db_engine, job_id)
    assert (job.state, job.progress, job.attempt) == ("ready", 100, 0)
    assert document.status == "ready"
    assert document.title == "ข้อบังคับทดสอบ ว่าด้วยการศึกษา"
    assert document.embedding_profile == "fake/384/test"
    assert document.segmenter_version and document.parser_version
    assert await _count(db_engine, Chunk.parent_id.is_not(None), Chunk.embedding.is_(None)) == 0
    assert await _count(db_engine, Chunk.parent_id.is_(None), Chunk.embedding.is_not(None)) == 0


async def test_every_stored_chunk_slices_back_out_of_the_artifact(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    """Record 008's offsets contract, checked on rows that went through the database."""
    job_id = await _submit(db_engine, storage)
    await run_job(job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384))
    _, document = await _state(db_engine, job_id)
    assert document.text_storage_key is not None
    artifact = json.loads(await storage.get(document.text_storage_key))

    async with db_engine.connect() as conn:
        rows = (
            await conn.execute(
                select(
                    Chunk.text,
                    Chunk.char_start,
                    Chunk.char_end,
                    Chunk.lexeme_source,
                    Chunk.parent_id,
                )
            )
        ).all()
    assert rows
    for row in rows:
        assert artifact["text"][row.char_start : row.char_end] == row.text
        assert (row.lexeme_source is None) == (row.parent_id is None)


async def test_a_killed_worker_resumes_embedding_instead_of_starting_over(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)

    with pytest.raises(Killed):
        await run_job(job_id, engine=db_engine, storage=storage, provider=KillAfter(batches=1))

    job, document = await _state(db_engine, job_id)
    assert job.state == "embedding"
    assert document.status == "pending"  # not retrievable while half-embedded
    embedded = await _count(db_engine, Chunk.embedding.is_not(None))
    total = await _count(db_engine, Chunk.parent_id.is_not(None))
    assert embedded == pipeline.EMBED_BATCH < total
    artifact_key = document.text_storage_key
    async with db_engine.connect() as conn:
        chunk_ids_before = set(await conn.scalars(select(Chunk.id)))

    resumed = FakeProvider(dimensions=384)
    assert await run_job(job_id, engine=db_engine, storage=storage, provider=resumed) == "ready"

    # Only the missing vectors were computed, and nothing was re-parsed or re-chunked.
    assert sum(resumed.batch_sizes) == total - embedded
    _, document = await _state(db_engine, job_id)
    assert document.text_storage_key == artifact_key
    async with db_engine.connect() as conn:
        assert set(await conn.scalars(select(Chunk.id))) == chunk_ids_before


async def test_a_crash_during_chunking_rewrites_the_chunks(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    with pytest.raises(Killed):
        await run_job(job_id, engine=db_engine, storage=storage, provider=KillAfter(batches=0))
    async with db_engine.begin() as conn:  # put the job back as if it died mid-chunking
        await conn.execute(
            text("UPDATE ingest_jobs SET state = 'chunking' WHERE id = :id"), {"id": job_id}
        )

    assert (
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384)
        )
        == "ready"
    )
    async with db_engine.connect() as conn:
        duplicates = await conn.scalar(
            text(
                "SELECT count(*) FROM (SELECT parent_id, ordinal FROM chunks "
                "GROUP BY document_id, parent_id, ordinal HAVING count(*) > 1) d"
            )
        )
    assert duplicates == 0


async def test_a_permanent_error_fails_at_once_with_its_reason(
    db_engine: AsyncEngine, storage: LocalDiskStorage, encrypted_pdf: bytes
) -> None:
    job_id = await _submit(db_engine, storage, data=encrypted_pdf, mime="application/pdf")

    assert (
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384)
        )
        == "failed"
    )

    job, document = await _state(db_engine, job_id)
    assert (job.state, job.error_kind, job.attempt) == ("failed", "permanent", 1)
    assert job.error_detail and "Encrypted" in job.error_detail
    assert document.status == "failed"


async def test_a_document_with_no_text_is_permanent(
    db_engine: AsyncEngine, storage: LocalDiskStorage, blank_pdf: bytes
) -> None:
    job_id = await _submit(db_engine, storage, data=blank_pdf, mime="application/pdf")
    await run_job(job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384))
    job, _ = await _state(db_engine, job_id)
    assert (job.state, job.error_kind) == ("failed", "permanent")


async def test_a_transient_error_asks_for_a_retry_with_backoff(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)

    with pytest.raises(RetryLater) as retry:
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=Unreachable(dimensions=384)
        )

    assert retry.value.delay == 2.0
    job, document = await _state(db_engine, job_id)
    assert (job.state, job.error_kind, job.attempt) == ("embedding", "transient", 1)
    assert document.status == "pending"


async def test_transient_errors_give_up_after_the_attempt_limit(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    for _ in range(MAX_ATTEMPTS - 1):
        with pytest.raises(RetryLater):
            await run_job(
                job_id, engine=db_engine, storage=storage, provider=Unreachable(dimensions=384)
            )

    assert (
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=Unreachable(dimensions=384)
        )
        == "failed"
    )
    job, _ = await _state(db_engine, job_id)
    assert (job.error_kind, job.attempt) == ("transient", MAX_ATTEMPTS)


async def test_an_unclassified_error_is_not_retried(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    assert (
        await run_job(job_id, engine=db_engine, storage=storage, provider=Buggy(dimensions=384))
        == "failed"
    )
    job, _ = await _state(db_engine, job_id)
    assert job.error_kind == "permanent" and job.error_detail and "KeyError" in job.error_detail


async def test_a_wrong_width_provider_is_permanent(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    assert (
        await run_job(
            job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=1024)
        )
        == "failed"
    )


async def test_a_job_held_by_another_worker_is_left_alone(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    async with db_engine.connect() as other:
        await other.execute(select(func.pg_advisory_lock(lock_key(job_id))))

        assert (
            await run_job(
                job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384)
            )
            is None
        )

        job, _ = await _state(db_engine, job_id)
        assert job.state == "pending"


async def test_a_finished_job_is_not_run_again(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    await run_job(job_id, engine=db_engine, storage=storage, provider=FakeProvider(dimensions=384))
    again = FakeProvider(dimensions=384)
    assert await run_job(job_id, engine=db_engine, storage=storage, provider=again) == "ready"
    assert again.batch_sizes == []


async def test_identical_bytes_resolve_to_the_same_document(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with maker() as session:
        first = await submit(
            session, storage, data=REGULATION, filename="a.md", mime="text/markdown"
        )
    async with maker() as session:
        second = await submit(
            session, storage, data=REGULATION, filename="b.md", mime="text/markdown"
        )
    assert first.created and not second.created
    assert first.document.id == second.document.id
    assert second.job is not None and first.job is not None and second.job.id == first.job.id


async def test_a_failed_document_gets_a_new_job_on_reupload(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    job_id = await _submit(db_engine, storage)
    await run_job(job_id, engine=db_engine, storage=storage, provider=Buggy(dimensions=384))

    async with async_sessionmaker(db_engine, expire_on_commit=False)() as session:
        again = await submit(
            session, storage, data=REGULATION, filename="reg.md", mime="text/markdown"
        )
    assert again.created and again.job is not None and again.job.id != job_id
    assert again.document.status == "pending"


async def test_an_idempotency_key_attaches_to_the_existing_job(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with maker() as session:
        first = await submit(
            session,
            storage,
            data=REGULATION,
            filename="a.md",
            mime="text/markdown",
            idempotency_key="k-1",
        )
    async with maker() as session:
        second = await submit(
            session,
            storage,
            data=b"different bytes",
            filename="a.md",
            mime="text/markdown",
            idempotency_key="k-1",
        )
    assert not second.created and second.job and first.job and second.job.id == first.job.id


async def test_an_empty_upload_is_refused(
    db_engine: AsyncEngine, storage: LocalDiskStorage
) -> None:
    async with async_sessionmaker(db_engine)() as session:
        with pytest.raises(EmptyUpload):
            await submit(session, storage, data=b"", filename="a.md", mime="text/markdown")


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (ConnectionError(), "transient"),
        (TimeoutError(), "transient"),
        (KeyError(), "permanent"),
        (ValueError(), "permanent"),
    ],
)
def test_classification(error: Exception, kind: str) -> None:
    assert classify(error) == kind
