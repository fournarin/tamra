"""Ingestion jobs — the state machine from design record 002.

The job row is the only source of truth for progress. The API reports status by
reading one row, and a worker that died mid-run resumes from ``state`` instead
of starting the document over.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from tamra.db.base import Base, Timestamps, UUIDPrimaryKey, status_check


class JobState(enum.StrEnum):
    PENDING = "pending"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"


TERMINAL_STATES = frozenset({JobState.READY, JobState.FAILED})


class ErrorKind(enum.StrEnum):
    """Why a job failed, which decides whether it is retried.

    Retrying everything a fixed number of times is the default in most job
    queues and is wrong for a corrupt file: it turns a two-second error message
    into a ninety-second one and buries the cause under identical tracebacks.
    """

    #: Backend unreachable, timeout, storage 5xx — retry with backoff.
    TRANSIENT = "transient"
    #: Encrypted PDF, unsupported type, no extractable text — do not retry.
    PERMANENT = "permanent"


class IngestJob(Base, UUIDPrimaryKey, Timestamps):
    __tablename__ = "ingest_jobs"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )

    # A retried upload attaches to the running job instead of starting a second
    # one over the same document.
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)

    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default=JobState.PENDING)
    #: Human-readable detail within the state, e.g. "page 42/310".
    stage: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")

    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_kind: Mapped[str | None] = mapped_column(String(16))
    error_detail: Mapped[str | None] = mapped_column(Text)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        status_check("state", JobState, "state"),
        status_check("error_kind", ErrorKind, "error_kind"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        # A failure must say why. Without this an unclassified failure would
        # silently take the retry path meant for transient errors.
        CheckConstraint(
            "(state <> 'failed') OR (error_kind IS NOT NULL)",
            name="failed_has_error_kind",
        ),
        Index("ix_ingest_jobs_document_id", "document_id"),
        Index("ix_ingest_jobs_state_created_at", "state", "created_at"),
    )


__all__ = ["TERMINAL_STATES", "ErrorKind", "IngestJob", "JobState"]
