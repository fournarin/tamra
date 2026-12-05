"""The arq worker — ``arq tamra.worker.WorkerSettings``.

Thin on purpose: the state machine lives in :mod:`tamra.ingest.pipeline`, which
knows nothing about the queue. This module only translates between them.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

import structlog
from arq import Retry
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.core.config import get_settings
from tamra.db.models import EMBEDDING_DIMENSIONS, TERMINAL_STATES, IngestJob
from tamra.db.session import get_engine, get_sessionmaker
from tamra.embedding import get_provider
from tamra.ingest.pipeline import RetryLater, run_job
from tamra.storage import get_storage

log = structlog.get_logger()


async def unfinished_jobs(session: AsyncSession) -> list[uuid.UUID]:
    """Jobs a dead worker may have left mid-flight."""
    rows = await session.scalars(
        select(IngestJob.id)
        .where(IngestJob.state.not_in([s.value for s in TERMINAL_STATES]))
        .order_by(IngestJob.created_at)
    )
    return list(rows)


async def requeue_unfinished(
    session: AsyncSession, enqueue: Callable[[uuid.UUID], Awaitable[Any]]
) -> int:
    """Re-enqueue every non-terminal job.

    Duplicates are harmless: a job takes an advisory lock for its whole run and
    a second delivery returns at once (record 011).
    """
    jobs = await unfinished_jobs(session)
    for job_id in jobs:
        await enqueue(job_id)
    return len(jobs)


async def startup(ctx: dict[str, Any]) -> None:
    provider = get_provider()
    # Fail at boot, not at the far end of somebody's upload (record 009).
    provider.check_width(expected=EMBEDDING_DIMENSIONS)
    redis = ctx["redis"]
    async with get_sessionmaker()() as session:
        count = await requeue_unfinished(
            session, lambda job_id: redis.enqueue_job("ingest", str(job_id))
        )
    log.info("worker.started", requeued=count, profile=provider.profile)


async def ingest(ctx: dict[str, Any], job_id: str) -> str | None:
    try:
        state = await run_job(
            uuid.UUID(job_id),
            engine=get_engine(),
            storage=get_storage(),
            provider=get_provider(),
        )
    except RetryLater as retry:
        log.warning("ingest.retry", job_id=job_id, delay=retry.delay, reason=retry.reason)
        raise Retry(defer=retry.delay) from retry
    log.info("ingest.finished", job_id=job_id, state=state)
    return None if state is None else str(state)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ingest]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    # The pipeline counts its own attempts and fails the job itself; arq's limit
    # only has to be higher so it never pre-empts that decision.
    max_tries = 10
    job_timeout = 3600


__all__ = ["WorkerSettings", "ingest", "requeue_unfinished", "startup", "unfinished_jobs"]
