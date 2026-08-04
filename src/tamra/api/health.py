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
from tamra.db.revision import EXPECTED_REVISION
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

    Compares the applied migration revision against the one this code was
    written against, rather than asking whether a connection opens or whether
    ``alembic_version`` can be selected from. Both of those weaker checks pass
    on a database holding none of the schema the API needs: a downgrade leaves
    the version table in place and empty, and a database one migration behind
    keeps a row that simply names the wrong revision. In either case the API
    would accept traffic and fail on the first real query — a worse failure
    than refusing to become ready.
    """
    try:
        async with get_engine().connect() as conn:
            # At most one row: the history here is linear, so the branched
            # `alembic_version` that would hold several is not a state this
            # project can reach.
            applied = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError as exc:
        return f"error: {type(exc).__name__}"

    if applied is None:
        return "error: no migration applied"
    if applied != EXPECTED_REVISION:
        return f"error: schema at {applied}, expected {EXPECTED_REVISION}"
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
