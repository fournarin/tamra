"""Handing a job to the worker.

The API depends on this protocol, not on arq, so tests can observe what was
enqueued without a Redis — and so the app boots, and answers ``/readyz``,
whether or not the queue is reachable yet.
"""

import uuid
from typing import Any, Protocol


class Enqueuer(Protocol):
    async def enqueue(self, job_id: uuid.UUID) -> None: ...

    async def close(self) -> None: ...


class ArqEnqueuer:
    """Connects on first use rather than at startup."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._pool: Any = None

    async def enqueue(self, job_id: uuid.UUID) -> None:
        if self._pool is None:
            from arq import create_pool
            from arq.connections import RedisSettings

            self._pool = await create_pool(RedisSettings.from_dsn(self._redis_url))
        await self._pool.enqueue_job("ingest", str(job_id))

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None


__all__ = ["ArqEnqueuer", "Enqueuer"]
