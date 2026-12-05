"""ASGI entrypoint.

The app is built by a factory rather than defined at import time so tests can
construct an isolated instance per fixture instead of sharing global state.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from tamra.api.documents import router as documents_router
from tamra.api.health import router as health_router
from tamra.core.config import get_settings
from tamra.ingest.queue import ArqEnqueuer


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.enqueuer.close()

    app = FastAPI(
        title="tamra",
        version=settings.version,
        summary="Document Q&A that cites its sources — and abstains when it can't",
        lifespan=lifespan,
    )
    # Connects lazily, so the API boots and reports readiness without Redis.
    app.state.enqueuer = ArqEnqueuer(settings.redis_url)
    app.include_router(health_router)
    app.include_router(documents_router)
    return app


app = create_app()
