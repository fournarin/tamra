"""Append-only audit log.

No ``updated_at`` and no update path: a record that can be edited is not
evidence of anything. Rows are written and never touched again.

Uses a bigint identity key rather than a UUID — this is the highest-volume
table in the schema and the only one always read in insertion order.
"""

import uuid
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from tamra.db.base import Base, CreatedAt


class AuditLog(Base, CreatedAt):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    # Kept when the user is deleted: removing the actor must not erase the
    # record that the action happened.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str | None] = mapped_column(Text)
    subject_id: Mapped[uuid.UUID | None] = mapped_column()
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        Index("ix_audit_log_created_at", "created_at"),
        Index("ix_audit_log_actor_id_created_at", "actor_id", "created_at"),
        Index("ix_audit_log_subject_type_subject_id", "subject_type", "subject_id"),
    )


__all__ = ["AuditLog"]
