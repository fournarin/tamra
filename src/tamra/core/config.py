"""Application settings, loaded from the environment.

Every runtime knob lives here. Nothing else in the codebase reads ``os.environ``
directly — that rule keeps configuration auditable and makes the production
guard in :mod:`tamra.core.guard` (Phase 3) possible.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "ci", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="TAMRA_",
        extra="ignore",
    )

    app_name: str = "tamra"
    version: str = "0.0.1"
    environment: Environment = "local"
    log_level: str = "INFO"

    # Host ports are offset from the Postgres and Redis defaults because
    # docker-compose.yml publishes them there — see the comment on its postgres
    # service for why.
    database_url: str = Field(
        default="postgresql+psycopg://tamra:tamra@localhost:5433/tamra",
        description="Postgres DSN. Also hosts the pgvector index — see docs/design/001.",
    )
    redis_url: str = Field(
        default="redis://localhost:6380/0",
        description="Redis DSN. Cache plus the arq job queue.",
    )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings singleton.

    Cached so that tests can override it via ``get_settings.cache_clear()``
    rather than by monkeypatching the environment mid-run.
    """
    return Settings()
