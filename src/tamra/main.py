"""ASGI entrypoint.

The app is built by a factory rather than defined at import time so tests can
construct an isolated instance per fixture instead of sharing global state.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tamra.api.auth import router as auth_router
from tamra.api.chat import router as chat_router
from tamra.api.documents import router as documents_router
from tamra.api.health import router as health_router
from tamra.auth.sessions import RedisSessionStore
from tamra.core.config import get_settings
from tamra.ingest.queue import ArqEnqueuer
from tamra.web import STATIC


def create_app() -> FastAPI:
    settings = get_settings()
    # A guard, not a warning in a log: an open demo setting must not reach a
    # production deployment by accident (record 014).
    if settings.environment == "production" and not settings.auth_required:
        raise RuntimeError(
            "refusing to start: TAMRA_AUTH_REQUIRED=false with TAMRA_ENVIRONMENT=production"
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.enqueuer.close()
        await app.state.sessions.close()

    app = FastAPI(
        title="tamra",
        version=settings.version,
        summary="Document Q&A that cites its sources — and abstains when it can't",
        lifespan=lifespan,
    )
    # Connects lazily, so the API boots and reports readiness without Redis.
    app.state.enqueuer = ArqEnqueuer(settings.redis_url)
    app.include_router(health_router)
    app.state.sessions = RedisSessionStore(
        settings.redis_url, ttl_seconds=settings.session_ttl_seconds
    )
    app.include_router(auth_router)
    app.include_router(documents_router)
    app.include_router(chat_router)
    # Last, so every API route above wins over a static path of the same name.
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="web")
    return app


app = create_app()
