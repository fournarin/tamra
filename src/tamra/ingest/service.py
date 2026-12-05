"""Accepting a file for ingestion — the part of record 011 that runs in the API.

Shared by the upload endpoint and the evaluation harness, so the harness indexes
its corpus by the same route a user's upload takes.
"""

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import PurePath

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import Document, DocumentStatus, IngestJob
from tamra.storage import StorageBackend


class EmptyUpload(ValueError):
    """A zero-byte body: nothing to store and nothing to parse."""


@dataclass(frozen=True)
class Submitted:
    document: Document
    job: IngestJob | None
    #: True when this call created a job that now needs enqueuing.
    created: bool


async def submit(
    session: AsyncSession,
    storage: StorageBackend,
    *,
    data: bytes,
    filename: str,
    mime: str,
    idempotency_key: str | None = None,
    uploaded_by: uuid.UUID | None = None,
) -> Submitted:
    """Store the file and create its job — or return the ones that already exist.

    A byte-identical file resolves to its document (record 002). A document
    whose ingestion failed gets a new job: the failure may have been transient,
    or the parser fixed since.
    """
    if not data:
        raise EmptyUpload("the request body is empty")

    if idempotency_key is not None:
        existing_job = await session.scalar(
            select(IngestJob).where(IngestJob.idempotency_key == idempotency_key)
        )
        if existing_job is not None:
            document = await session.get(Document, existing_job.document_id)
            assert document is not None
            return Submitted(document, existing_job, created=False)

    digest = hashlib.sha256(data).hexdigest()
    document = await session.scalar(select(Document).where(Document.sha256 == digest))
    if document is not None and document.status != DocumentStatus.FAILED:
        return Submitted(document, await latest_job(session, document.id), created=False)

    key = await storage.put(data)
    if document is None:
        document = Document(
            sha256=digest,
            title=PurePath(filename).stem or filename,
            filename=filename,
            mime=mime,
            storage_key=key,
            uploaded_by=uploaded_by,
        )
        session.add(document)
        try:
            await session.flush()
        except IntegrityError:
            # A concurrent upload of the same bytes won the unique constraint.
            await session.rollback()
            winner = await session.scalar(select(Document).where(Document.sha256 == digest))
            assert winner is not None
            return Submitted(winner, await latest_job(session, winner.id), created=False)
    else:
        # Re-ingest from scratch: a failed parse may have stored nothing usable.
        document.status = DocumentStatus.PENDING
        document.text_storage_key = None

    job = IngestJob(
        document_id=document.id,
        idempotency_key=idempotency_key or f"auto:{uuid.uuid4()}",
    )
    session.add(job)
    await session.commit()
    await session.refresh(document)
    await session.refresh(job)
    return Submitted(document, job, created=True)


async def latest_job(session: AsyncSession, document_id: uuid.UUID) -> IngestJob | None:
    job: IngestJob | None = await session.scalar(
        select(IngestJob)
        .where(IngestJob.document_id == document_id)
        .order_by(IngestJob.created_at.desc())
        .limit(1)
    )
    return job


__all__ = ["EmptyUpload", "Submitted", "latest_job", "submit"]
