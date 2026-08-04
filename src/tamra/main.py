"""ASGI entrypoint.

The app is built by a factory rather than defined at import time so tests can
construct an isolated instance per fixture instead of sharing global state.
"""

from fastapi import FastAPI

from tamra.api.health import router as health_router
from tamra.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="tamra",
        version=settings.version,
        summary="Document Q&A that cites its sources — and abstains when it can't",
    )
    app.include_router(health_router)
    return app


app = create_app()
