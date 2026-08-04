"""Liveness and readiness probes.

``/healthz`` answers "is this process up" and must never touch a dependency —
a liveness probe that fails when Postgres blips will get the API restarted for
no reason.

``/readyz`` answers "can this process serve traffic" and *will* check
dependencies once there are any (Phase 1). It reports its checks individually
so an operator can tell which dependency is the problem.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from tamra.core.config import Settings, get_settings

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


@router.get("/readyz", response_model=ReadyResponse)
async def readyz() -> ReadyResponse:
    # Phase 1 populates this with real Postgres / Redis probes.
    checks: dict[str, str] = {}
    return ReadyResponse(ready=all(v == "ok" for v in checks.values()), checks=checks)
