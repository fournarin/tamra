"""Chat sessions and the ask endpoint — record 014.

``POST …/ask`` answers with JSON, or with server-sent events when the request
sends ``Accept: text/event-stream``: one route, two representations of a turn.
Each question is retrieved on its own; earlier turns are a transcript, not
context (record 014).
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tamra.answer import Answer, answer_events
from tamra.api.deps import generator_dep, provider_dep
from tamra.api.sse import SSE_HEADERS, event
from tamra.auth.deps import CurrentUser
from tamra.core.config import get_settings
from tamra.db.models import ChatSession, Document, Message, MessageCitation, MessageRole, User
from tamra.db.session import get_session, get_sessionmaker
from tamra.embedding import EmbeddingProvider
from tamra.generation import Generator, GeneratorError

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])

Session = Annotated[AsyncSession, Depends(get_session)]


class CitationOut(BaseModel):
    marker: int
    document_id: uuid.UUID
    document_title: str
    chunk_id: uuid.UUID | None
    page_from: int | None
    page_to: int | None
    char_start: int
    char_end: int


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    outcome: str | None
    retrieval_report: dict[str, Any] | None
    citations: list[CitationOut]
    created_at: datetime


class SessionOut(BaseModel):
    id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class SessionDetail(SessionOut):
    messages: list[MessageOut]


class NewSession(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AskOut(BaseModel):
    session_id: uuid.UUID
    question: MessageOut
    answer: MessageOut


def _session_out(chat: ChatSession) -> SessionOut:
    return SessionOut(
        id=chat.id, title=chat.title, created_at=chat.created_at, updated_at=chat.updated_at
    )


async def _message_out(session: AsyncSession, message: Message) -> MessageOut:
    citations = list(
        await session.scalars(
            select(MessageCitation)
            .where(MessageCitation.message_id == message.id)
            .order_by(MessageCitation.marker)
        )
    )
    titles: dict[uuid.UUID, str] = {}
    if citations:
        rows = await session.execute(
            select(Document.id, Document.title).where(
                Document.id.in_({c.document_id for c in citations})
            )
        )
        titles = {row.id: row.title for row in rows}
    return MessageOut(
        id=message.id,
        role=message.role,
        content=message.content,
        outcome=message.outcome,
        retrieval_report=message.retrieval_report,
        citations=[
            CitationOut(
                marker=c.marker,
                document_id=c.document_id,
                document_title=titles.get(c.document_id, ""),
                chunk_id=c.chunk_id,
                page_from=c.page_from,
                page_to=c.page_to,
                char_start=c.char_start,
                char_end=c.char_end,
            )
            for c in citations
        ],
        created_at=message.created_at,
    )


async def _owned(session: AsyncSession, session_id: uuid.UUID, user: User) -> ChatSession:
    chat = await session.get(ChatSession, session_id)
    # 404, not 403: another user's session id is not confirmed to exist.
    if chat is None or chat.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such chat session")
    return chat


@router.post("/sessions", status_code=status.HTTP_201_CREATED, response_model=SessionOut)
async def create_session(body: NewSession, session: Session, user: CurrentUser) -> SessionOut:
    chat = ChatSession(user_id=user.id, title=body.title)
    session.add(chat)
    await session.commit()
    await session.refresh(chat)
    return _session_out(chat)


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(session: Session, user: CurrentUser) -> list[SessionOut]:
    chats = await session.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(100)
    )
    return [_session_out(chat) for chat in chats]


@router.get("/sessions/{session_id}", response_model=SessionDetail)
async def get_chat(session_id: uuid.UUID, session: Session, user: CurrentUser) -> SessionDetail:
    chat = await _owned(session, session_id, user)
    messages = await session.scalars(
        select(Message)
        .where(Message.session_id == chat.id)
        .options(selectinload(Message.citations))
        .order_by(Message.created_at, Message.id)
    )
    return SessionDetail(
        **_session_out(chat).model_dump(),
        messages=[await _message_out(session, m) for m in messages],
    )


async def _save_question(session: AsyncSession, chat: ChatSession, question: str) -> Message:
    message = Message(session_id=chat.id, role=MessageRole.USER, content=question)
    session.add(message)
    if not chat.title:
        chat.title = question[:80]
    # Committed on its own so it sorts before the answer: `now()` is per
    # transaction, and two rows in one would share a timestamp.
    await session.commit()
    await session.refresh(message)
    return message


async def _save_answer(session: AsyncSession, chat_id: uuid.UUID, result: Answer) -> Message:
    message = Message(
        session_id=chat_id,
        role=MessageRole.ASSISTANT,
        content=result.text,
        outcome=result.outcome,
        retrieval_report=result.report,
    )
    session.add(message)
    await session.flush()
    for citation in result.citations:
        session.add(
            MessageCitation(
                message_id=message.id,
                marker=citation.marker,
                chunk_id=citation.chunk_id,
                document_id=citation.document_id,
                page_from=citation.page_from,
                page_to=citation.page_to,
                char_start=citation.char_start,
                char_end=citation.char_end,
            )
        )
    # A SQL expression, not a Python value: `updated_at` is server-generated on
    # update, so reading it here would be a lazy load inside async code.
    await session.execute(
        update(ChatSession).where(ChatSession.id == chat_id).values(updated_at=func.now())
    )
    await session.commit()
    await session.refresh(message)
    return message


@router.post("/sessions/{session_id}/ask", response_model=AskOut)
async def ask(
    session_id: uuid.UUID,
    body: AskIn,
    request: Request,
    session: Session,
    user: CurrentUser,
    provider: Annotated[EmbeddingProvider, Depends(provider_dep)],
    generator: Annotated[Generator, Depends(generator_dep)],
) -> Any:
    chat = await _owned(session, session_id, user)
    question = await _save_question(session, chat, body.question)
    settings = get_settings()

    if "text/event-stream" in request.headers.get("accept", ""):
        chat_id = chat.id
        question_out = await _message_out(session, question)

        async def stream() -> AsyncIterator[str]:
            # A fresh session: the request's own may be closed once streaming starts.
            async with get_sessionmaker()() as own:
                yield event("question", question_out.model_dump(mode="json"))
                try:
                    async for name, payload in answer_events(
                        body.question,
                        session=own,
                        provider=provider,
                        generator=generator,
                        settings=settings,
                    ):
                        if name == "done":
                            saved = await _save_answer(own, chat_id, payload)
                            out = await _message_out(own, saved)
                            yield event("done", out.model_dump(mode="json"))
                        else:
                            yield event(name, payload)
                except GeneratorError as exc:
                    yield event("error", {"detail": str(exc)})

        return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)

    result: Answer | None = None
    try:
        async for name, payload in answer_events(
            body.question,
            session=session,
            provider=provider,
            generator=generator,
            settings=settings,
        ):
            if name == "done":
                result = payload
    except GeneratorError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    assert result is not None
    saved = await _save_answer(session, chat.id, result)
    return AskOut(
        session_id=chat.id,
        question=await _message_out(session, question),
        answer=await _message_out(session, saved),
    )


__all__ = ["router"]
