"""Append-only audit entries. Written in the caller's transaction."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import AuditLog


async def record(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    subject: tuple[str, uuid.UUID] | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            subject_type=subject[0] if subject else None,
            subject_id=subject[1] if subject else None,
            detail=detail,
        )
    )


__all__ = ["record"]
