"""The worker's own logic: recovery on startup and the retry translation."""

import uuid

import pytest
from arq import Retry
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from tamra import worker
from tamra.db.models import Document, IngestJob
from tamra.ingest.pipeline import RetryLater


async def test_startup_requeues_every_unfinished_job(db_engine: AsyncEngine) -> None:
    maker = async_sessionmaker(db_engine, expire_on_commit=False)
    async with maker() as session:
        ids = {}
        for n, state in enumerate(["pending", "embedding", "ready", "failed"]):
            document = Document(
                sha256=f"{n:064x}", title="t", filename="f", mime="text/plain", storage_key="k"
            )
            session.add(document)
            await session.flush()
            job = IngestJob(
                document_id=document.id,
                idempotency_key=f"k{n}",
                state=state,
                error_kind="permanent" if state == "failed" else None,
            )
            session.add(job)
            await session.flush()
            ids[state] = job.id
        await session.commit()

    seen: list[uuid.UUID] = []

    async def enqueue(job_id: uuid.UUID) -> None:
        seen.append(job_id)

    async with maker() as session:
        assert await worker.requeue_unfinished(session, enqueue) == 2
    assert set(seen) == {ids["pending"], ids["embedding"]}


async def test_a_transient_failure_becomes_an_arq_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    async def flaky(*args: object, **kwargs: object) -> None:
        raise RetryLater(8.0, "unreachable")

    monkeypatch.setattr(worker, "run_job", flaky)
    monkeypatch.setattr(worker, "get_provider", lambda: None)
    monkeypatch.setattr(worker, "get_storage", lambda: None)
    with pytest.raises(Retry):
        await worker.ingest({}, str(uuid.uuid4()))


def test_the_worker_exposes_the_ingest_function() -> None:
    assert worker.ingest in worker.WorkerSettings.functions
    assert worker.WorkerSettings.max_tries > 5
