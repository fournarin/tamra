"""Chat sessions, messages, and the citations attached to an answer.

``messages.outcome`` records which of the two gates in design record 003 the
turn ended at. That column is what makes false-answer rate a database query
rather than a log-scraping exercise when the evaluation harness arrives.
"""

import enum
import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tamra.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, status_check


class MessageRole(enum.StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class AnswerOutcome(enum.StrEnum):
    """How an assistant turn ended.

    The two abstention values correspond to the two gates: one refused before
    the model was called, the other rejected what the model produced.
    """

    ANSWERED = "answered"
    #: Gate 1 — nothing cleared the relevance floor, so no model call was made.
    ABSTAINED_NO_EVIDENCE = "abstained_no_evidence"
    #: Gate 2 — the answer cited nothing that was actually provided.
    ABSTAINED_NO_CITATION = "abstained_no_citation"


class ChatSession(Base, UUIDPrimaryKey, Timestamps):
    __tablename__ = "chat_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(Text)

    messages: Mapped[list["Message"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_chat_sessions_user_id_updated_at", "user_id", "updated_at"),)


class Message(Base, UUIDPrimaryKey, CreatedAt):
    __tablename__ = "messages"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    #: Assistant turns only.
    outcome: Mapped[str | None] = mapped_column(String(32))
    #: Which gate fired, scores, documents in scope. Attached to every answer so
    #: an unexpected abstention is diagnosable from the response alone.
    retrieval_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    session: Mapped[ChatSession] = relationship(back_populates="messages")
    citations: Mapped[list["MessageCitation"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )

    __table_args__ = (
        status_check("role", MessageRole, "role"),
        status_check("outcome", AnswerOutcome, "outcome"),
        Index("ix_messages_session_id_created_at", "session_id", "created_at"),
    )


class MessageCitation(Base, UUIDPrimaryKey, CreatedAt):
    """One resolved ``[n]`` marker from an answer.

    The document reference and span are stored here rather than reached through
    ``chunk_id`` alone. Re-ingesting a document rewrites its chunks, so a
    citation that could only be resolved through a live chunk row would break
    on every re-index — the answer would silently lose the evidence it was
    accepted on.
    """

    __tablename__ = "message_citations"

    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    #: The number the model wrote in the answer.
    marker: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )

    page_from: Mapped[int | None] = mapped_column(Integer)
    page_to: Mapped[int | None] = mapped_column(Integer)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)

    message: Mapped[Message] = relationship(back_populates="citations")

    __table_args__ = (
        UniqueConstraint("message_id", "marker"),
        Index("ix_message_citations_document_id", "document_id"),
    )


__all__ = [
    "AnswerOutcome",
    "ChatSession",
    "Message",
    "MessageCitation",
    "MessageRole",
]
