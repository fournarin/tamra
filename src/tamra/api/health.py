"""Liveness and readiness probes.

``/healthz`` answers "is this process up" and must never touch a dependency — a
liveness probe that fails when Postgres blips gets the API restarted for no
reason, turning a brief outage into a longer one.

``/readyz`` answers "can this process serve traffic" and does check
dependencies. It reports each one separately so an operator can tell which is
at fault without reading logs.
"""

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from tamra.core.config import Settings, get_settings
from tamra.db.session import get_engine

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    environment: str


class ReadyResponse(BaseModel):
    ready: bool
    checks: dict[str, str]


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    settings: Settings = get_settings()
    return HealthResponse(version=settings.version, environment=settings.environment)


async def _check_database() -> str:
    """Report the database as ``ok`` or as the reason it is not.

    Queries ``alembic_version`` rather than ``SELECT 1``: this checks that the
    schema is present, not merely that a connection opens. An API pointed at an
    unmigrated database would otherwise accept traffic and fail on the first
    real query, which is a worse failure than refusing to become ready.
    """
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1 FROM alembic_version LIMIT 1"))
    except SQLAlchemyError as exc:
        return f"error: {type(exc).__name__}"
    return "ok"


@router.get("/readyz", response_model=ReadyResponse)
async def readyz(response: Response) -> ReadyResponse:
    checks = {"database": await _check_database()}
    ready = all(v == "ok" for v in checks.values())
    if not ready:
        # Answering 200 while reporting failure in the body gives a load
        # balancer nothing to act on.
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(ready=ready, checks=checks)
