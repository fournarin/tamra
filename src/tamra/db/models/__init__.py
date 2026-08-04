"""ORM models.

Importing this package registers every table on ``Base.metadata``. Alembic's
``env.py`` and the schema-drift test both depend on that, so a new model must
be re-exported here or it will be invisible to both.
"""

from tamra.db.models.audit import AuditLog
from tamra.db.models.chat import (
    AnswerOutcome,
    ChatSession,
    Message,
    MessageCitation,
    MessageRole,
)
from tamra.db.models.document import EMBEDDING_DIMENSIONS, Chunk, Document, DocumentStatus
from tamra.db.models.ingest_job import TERMINAL_STATES, ErrorKind, IngestJob, JobState
from tamra.db.models.user import User

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "TERMINAL_STATES",
    "AnswerOutcome",
    "AuditLog",
    "ChatSession",
    "Chunk",
    "Document",
    "DocumentStatus",
    "ErrorKind",
    "IngestJob",
    "JobState",
    "Message",
    "MessageCitation",
    "MessageRole",
    "User",
]
