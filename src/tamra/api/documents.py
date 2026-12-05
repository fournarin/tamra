"""Upload, list and read documents; watch ingestion — design record 011."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.api.deps import get_enqueuer, storage_dep
from tamra.api.sse import SSE_HEADERS, event
from tamra.audit import record
from tamra.auth.deps import CurrentUser
from tamra.core.config import get_settings
from tamra.db.models import TERMINAL_STATES, Document, IngestJob
from tamra.db.session import get_session, get_sessionmaker
from tamra.ingest.parse import PDF_MIME, TEXT_MIMES
from tamra.ingest.queue import Enqueuer
from tamra.ingest.service import EmptyUpload, latest_job, submit
from tamra.storage import ObjectNotFound, StorageBackend

router = APIRouter(prefix="/api/v1", tags=["documents"])

ACCEPTED_TYPES = frozenset({PDF_MIME, *TEXT_MIMES})

Session = Annotated[AsyncSession, Depends(get_session)]
Storage = Annotated[StorageBackend, Depends(storage_dep)]


class JobOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    state: str
    stage: str | None
    progress: int
    attempt: int
    error_kind: str | None
    error_detail: str | None

    @classmethod
    def of(cls, job: IngestJob) -> "JobOut":
        return cls(
            id=job.id,
            document_id=job.document_id,
            state=job.state,
            stage=job.stage,
            progress=job.progress,
            attempt=job.attempt,
            error_kind=job.error_kind,
            error_detail=job.error_detail,
        )


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    filename: str
    mime: str
    status: str
    page_count: int | None
    sha256: str
    created_at: datetime

    @classmethod
    def of(cls, document: Document) -> "DocumentOut":
        return cls(
            id=document.id,
            title=document.title,
            filename=document.filename,
            mime=document.mime,
            status=document.status,
            page_count=document.page_count,
            sha256=document.sha256,
            created_at=document.created_at,
        )


class UploadOut(BaseModel):
    document: DocumentOut
    job: JobOut | None
    created: bool


class DocumentWithJob(DocumentOut):
    job: JobOut | None


class DocumentPage(BaseModel):
    items: list[DocumentWithJob]
    total: int
    limit: int
    offset: int


class TextArtifact(BaseModel):
    document_id: uuid.UUID
    title: str
    parser_version: str
    text: str
    pages: list[tuple[int, int]]


@router.post("/documents", status_code=status.HTTP_201_CREATED, response_model=UploadOut)
async def upload(
    request: Request,
    response: Response,
    session: Session,
    storage: Storage,
    user: CurrentUser,
    enqueuer: Annotated[Enqueuer, Depends(get_enqueuer)],
    x_filename: Annotated[str, Header(min_length=1, max_length=255)],
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> UploadOut:
    """Upload a file as the raw request body.

    Type and size are checked from the headers **before the body is read**;
    the body is then read under a hard cap so an absent or false
    ``Content-Length`` cannot get past it.
    """
    limit = get_settings().max_upload_bytes
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime not in ACCEPTED_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"unsupported type {mime or '(none)'}; accepted: {', '.join(sorted(ACCEPTED_TYPES))}",
        )
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"limit is {limit} bytes")

    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"limit is {limit} bytes")

    try:
        result = await submit(
            session,
            storage,
            data=bytes(body),
            filename=x_filename,
            mime=mime,
            idempotency_key=idempotency_key,
            uploaded_by=user.id,
        )
    except EmptyUpload as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if result.created and result.job is not None:
        await record(
            session,
            actor_id=user.id,
            action="document.upload",
            subject=("document", result.document.id),
            detail={"filename": x_filename, "bytes": len(body)},
        )
        await session.commit()
        await enqueuer.enqueue(result.job.id)
    else:
        response.status_code = status.HTTP_200_OK
    return UploadOut(
        document=DocumentOut.of(result.document),
        job=JobOut.of(result.job) if result.job else None,
        created=result.created,
    )


@router.get("/documents", response_model=DocumentPage)
async def list_documents(
    session: Session,
    _user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    total = await session.scalar(select(func.count()).select_from(Document)) or 0
    documents = await session.scalars(
        select(Document).order_by(Document.created_at.desc()).limit(limit).offset(offset)
    )
    items = []
    for document in documents:
        job = await latest_job(session, document.id)
        items.append(
            DocumentWithJob(
                **DocumentOut.of(document).model_dump(), job=JobOut.of(job) if job else None
            )
        )
    return DocumentPage(items=items, total=total, limit=limit, offset=offset)


async def _document(session: AsyncSession, document_id: uuid.UUID) -> Document:
    document = await session.get(Document, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such document")
    return document


@router.get("/documents/{document_id}", response_model=DocumentWithJob)
async def get_document(
    document_id: uuid.UUID, session: Session, _user: CurrentUser
) -> DocumentWithJob:
    document = await _document(session, document_id)
    job = await latest_job(session, document.id)
    return DocumentWithJob(
        **DocumentOut.of(document).model_dump(), job=JobOut.of(job) if job else None
    )


@router.get("/documents/{document_id}/text", response_model=TextArtifact)
async def get_text(
    document_id: uuid.UUID, session: Session, storage: Storage, _user: CurrentUser
) -> TextArtifact:
    """The record-007 artifact: the coordinate system every citation uses."""
    document = await _document(session, document_id)
    if document.text_storage_key is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "document has not been parsed yet")
    try:
        artifact: dict[str, Any] = json.loads(await storage.get(document.text_storage_key))
    except ObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "text artifact is missing") from exc
    return TextArtifact(
        document_id=document.id,
        title=document.title,
        parser_version=artifact["parser_version"],
        text=artifact["text"],
        pages=[(int(a), int(b)) for a, b in artifact["pages"]],
    )


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, session: Session, _user: CurrentUser) -> JobOut:
    job = await session.get(IngestJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such job")
    return JobOut.of(job)


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: uuid.UUID, session: Session, _user: CurrentUser) -> StreamingResponse:
    """Progress as server-sent events, read from the job row (record 011)."""
    if await session.get(IngestJob, job_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such job")
    interval = get_settings().sse_poll_seconds

    async def stream() -> AsyncIterator[str]:
        last: tuple[str, str | None, int] | None = None
        maker = get_sessionmaker()
        while True:
            async with maker() as poll:
                job = await poll.get(IngestJob, job_id)
            if job is None:
                yield event("error", {"detail": "job disappeared"})
                return
            snapshot = (job.state, job.stage, job.progress)
            if snapshot != last:
                last = snapshot
                yield event("progress", JobOut.of(job).model_dump(mode="json"))
            if job.state in TERMINAL_STATES:
                yield event("done", JobOut.of(job).model_dump(mode="json"))
                return
            await asyncio.sleep(interval)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


__all__ = ["router"]
