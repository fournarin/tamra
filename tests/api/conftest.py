"""An application wired to the test database, with fakes at the three edges:
the queue, the embedding model, and the generator."""

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tamra.api.deps import generator_dep, get_enqueuer, provider_dep
from tamra.auth.deps import get_session_store
from tamra.auth.sessions import MemorySessionStore
from tamra.db.session import get_engine
from tamra.embedding.fake import FakeProvider
from tamra.generation.providers import FakeGenerator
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
    sessions: MemorySessionStore
    provider: FakeProvider
    generator: FakeGenerator

    async def ingest(self, job_id: uuid.UUID | str) -> None:
        """Run the pipeline inline, as the worker would."""
        await run_job(
            uuid.UUID(str(job_id)),
            engine=get_engine(),
            storage=get_storage(),
            provider=self.provider,
        )

    async def upload(self, body: bytes, name: str = "doc.md") -> dict:  # type: ignore[type-arg]
        response = await self.client.post(
            "/api/v1/documents",
            content=body,
            headers={"Content-Type": "text/markdown", "X-Filename": name},
        )
        data = response.json()
        if data.get("job"):
            await self.ingest(data["job"]["id"])
        return data  # type: ignore[no-any-return]


@pytest.fixture
async def api(
    test_database_url: str, db_engine: AsyncEngine, configure: Callable[..., None]
) -> AsyncIterator[Api]:
    configure(database_url=test_database_url, auth_required="false")
    app = create_app()
    harness = Api(
        client=None,  # type: ignore[arg-type]
        enqueued=RecordingEnqueuer(),
        sessions=MemorySessionStore(),
        provider=FakeProvider(dimensions=384),
        generator=FakeGenerator("ไม่ได้ตั้งค่า"),
    )
    app.dependency_overrides[get_enqueuer] = lambda: harness.enqueued
    app.dependency_overrides[get_session_store] = lambda: harness.sessions
    app.dependency_overrides[provider_dep] = lambda: harness.provider
    app.dependency_overrides[generator_dep] = lambda: harness.generator
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        harness.client = client
        yield harness
    await get_engine().dispose()
