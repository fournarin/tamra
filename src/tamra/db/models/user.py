"""Users.

Deliberately minimal for Phase 1: an identity to attribute uploads and chat to,
and a subject for the audit log. Roles, per-document access, and OAuth belong to
Phase 3 — building them now would delay the part of the project that is
actually interesting.
"""

from sqlalchemy import Boolean, Text
from sqlalchemy.orm import Mapped, mapped_column

from tamra.db.base import Base, Timestamps, UUIDPrimaryKey


class User(Base, UUIDPrimaryKey, Timestamps):
    __tablename__ = "users"

    # Stored lowercased by the service layer so uniqueness is case-insensitive
    # without a citext extension or a functional index.
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


__all__ = ["User"]
