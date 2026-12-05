"""An application wired to the test database, with an enqueuer that records."""

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tamra.api.deps import get_enqueuer
from tamra.db.session import get_engine
from tamra.embedding.fake import FakeProvider
from tamra.ingest.pipeline import run_job
from tamra.main import create_app
from tamra.storage import get_storage


@dataclass
class RecordingEnqueuer:
    jobs: list[uuid.UUID] = field(default_factory=list)

    async def enqueue(self, job_id: uuid.UUID) -> None:
        self.jobs.append(job_id)

    async def close(self) -> None:
        return None


@dataclass
class Api:
    client: httpx.AsyncClient
    enqueued: RecordingEnqueuer

    async def ingest(self, job_id: uuid.UUID | str) -> None:
        """Run the pipeline inline, as the worker would."""
        await run_job(
            uuid.UUID(str(job_id)),
            engine=get_engine(),
            storage=get_storage(),
            provider=FakeProvider(dimensions=384),
        )


@pytest.fixture
async def api(
    test_database_url: str, db_engine: AsyncEngine, configure: Callable[..., None]
) -> AsyncIterator[Api]:
    configure(database_url=test_database_url, auth_required="false")
    app = create_app()
    recorder = RecordingEnqueuer()
    app.dependency_overrides[get_enqueuer] = lambda: recorder
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Api(client=client, enqueued=recorder)
    await get_engine().dispose()
