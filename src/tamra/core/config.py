"""Application settings, loaded from the environment.

Every runtime knob lives here. Nothing else in the codebase reads ``os.environ``
directly — that rule keeps configuration auditable and makes the production
guard in :mod:`tamra.core.guard` (Phase 3) possible.
"""

from functools import lru_cache
from pathlib import Path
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
    # Gitignored, and created on first write: a fresh clone has no such
    # directory, and failing the first upload on that would be a poor way to
    # learn it.
    # Record 009. 384 dimensions, 0.22 GB, ONNX on CPU. The quality profile
    # (intfloat/multilingual-e5-large, 1024) is a migration and a full re-embed
    # away, not a configuration change, because the column width is DDL.
    embedding_model: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        description="Embedding profile. Changing the width requires a migration.",
    )
    # Where downloaded model weights live. Anchored and gitignored (`/models/`).
    # fastembed's own default is the system temp directory, which a CI cache
    # cannot name stably and a container loses on every restart.
    model_cache_dir: Path = Field(
        default=Path("models"),
        description="Download cache for embedding model weights.",
    )
    max_upload_bytes: int = Field(
        default=20 * 1024 * 1024,
        description="Uploads larger than this are refused before the body is read (record 011).",
    )
    sse_poll_seconds: float = Field(
        default=0.5,
        description="How often a job-progress stream re-reads the job row (record 011).",
    )
    storage_path: Path = Field(
        default=Path("data/uploads"),
        description="Root for uploaded originals and extracted-text artifacts.",
    )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings singleton.

    Cached so that tests can override it via ``get_settings.cache_clear()``
    rather than by monkeypatching the environment mid-run.
    """
    return Settings()
