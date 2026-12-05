"""One question, end to end — the pipeline in record 003.

``retrieve → Gate 1 → evidence → generate → Gate 2``

Shared by the ask endpoint and the evaluation harness, so the numbers the
harness reports are numbers about the code users reach.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from tamra.core.config import Settings
from tamra.db.models import AnswerOutcome
from tamra.embedding import EmbeddingProvider
from tamra.generation import Generator, GeneratorError
from tamra.generation.grounding import (
    SYSTEM_PROMPT,
    CitationStream,
    Passage,
    build_evidence,
    build_prompt,
)
from tamra.retrieval.pipeline import RetrievalSettings, retrieve
from tamra.retrieval.store import PgVectorStore

#: Stored as the assistant message for an abstention. The retrieval report
#: beside it carries what was searched; this is only the sentence a reader sees.
ABSTAIN_NO_EVIDENCE = "ไม่พบข้อความในเอกสารที่มีอยู่ซึ่งตอบคำถามนี้ได้ จึงขอไม่ตอบ"
ABSTAIN_NO_CITATION = "คำตอบที่ได้ไม่ได้อ้างอิงหลักฐานที่ค้นพบ จึงขอไม่ตอบ"


@dataclass(frozen=True)
class Citation:
    marker: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_from: int | None
    page_to: int | None
    char_start: int
    char_end: int
    excerpt: str

    @classmethod
    def of(cls, passage: Passage) -> "Citation":
        return cls(
            marker=passage.number,
            chunk_id=passage.chunk_id,
            document_id=passage.document_id,
            document_title=passage.document_title,
            page_from=passage.page_from,
            page_to=passage.page_to,
            char_start=passage.char_start,
            char_end=passage.char_end,
            excerpt=passage.text[:240],
        )

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["chunk_id"] = str(self.chunk_id)
        data["document_id"] = str(self.document_id)
        return data


@dataclass(frozen=True)
class Answer:
    outcome: AnswerOutcome
    text: str
    citations: list[Citation]
    report: dict[str, Any]


def retrieval_settings(settings: Settings) -> RetrievalSettings:
    return RetrievalSettings(
        dense_limit=settings.dense_limit,
        lexical_limit=settings.lexical_limit,
        fused_limit=settings.fused_limit,
        rrf_k=settings.rrf_k,
        lexical_mode=settings.lexical_mode,
        floor=settings.relevance_floor,
    )


async def answer_events(
    question: str,
    *,
    session: AsyncSession,
    provider: EmbeddingProvider,
    generator: Generator,
    settings: Settings,
) -> AsyncIterator[tuple[str, Any]]:
    """Yield ``retrieval``, then ``token`` / ``citation`` events, then ``done``.

    ``token`` events begin only once the answer has cited a provided passage
    (record 013); an answer that never does produces none at all.
    Raises :class:`GeneratorError` when the generator cannot answer.
    """
    retrieval = await retrieve(
        question,
        store=PgVectorStore(session),
        provider=provider,
        settings=retrieval_settings(settings),
    )
    report = retrieval.report()
    report["generator"] = generator.name

    if not retrieval.passed:
        report["gate"] = "gate_1"
        report["outcome"] = AnswerOutcome.ABSTAINED_NO_EVIDENCE
        yield "retrieval", report
        yield "done", Answer(AnswerOutcome.ABSTAINED_NO_EVIDENCE, ABSTAIN_NO_EVIDENCE, [], report)
        return

    passages = await build_evidence(
        session,
        retrieval.candidates,
        budget_bytes=settings.evidence_budget_bytes,
        max_passages=settings.max_passages,
    )
    report["passages"] = [
        {
            "number": p.number,
            "document_title": p.document_title,
            "unit": p.unit,
            "page_from": p.page_from,
            "bytes": len(p.text.encode()),
        }
        for p in passages
    ]
    yield "retrieval", report

    gate = CitationStream(len(passages))
    stream = generator.stream(SYSTEM_PROMPT, build_prompt(question, passages))
    try:
        async with asyncio.timeout(settings.llm_timeout_seconds):
            async for piece in stream:
                for event in gate.feed(piece):
                    yield _render(event, passages)
    except TimeoutError as exc:
        raise GeneratorError(f"no complete answer within {settings.llm_timeout_seconds}s") from exc
    finally:
        # Closing the stream closes the HTTP request, which stops the model.
        await stream.aclose()
    for event in gate.finish():
        yield _render(event, passages)

    citations = [Citation.of(passages[m - 1]) for m in gate.markers]
    report["gate_2"] = {
        "passed": gate.released,
        "markers": gate.markers,
        "declined": gate.declined,
    }
    if not gate.released:
        report["gate"] = "gate_2"
        report["outcome"] = AnswerOutcome.ABSTAINED_NO_CITATION
        yield "done", Answer(AnswerOutcome.ABSTAINED_NO_CITATION, ABSTAIN_NO_CITATION, [], report)
        return
    report["gate"] = None
    report["outcome"] = AnswerOutcome.ANSWERED
    yield "done", Answer(AnswerOutcome.ANSWERED, gate.text.strip(), citations, report)


def _render(event: Any, passages: list[Passage]) -> tuple[str, Any]:
    if event.kind == "text":
        return "token", {"text": event.text}
    return "citation", Citation.of(passages[event.marker - 1]).as_dict()


async def answer(question: str, **kwargs: Any) -> Answer:
    final: Answer | None = None
    async for name, payload in answer_events(question, **kwargs):
        if name == "done":
            final = payload
    assert final is not None
    return final


__all__ = [
    "ABSTAIN_NO_CITATION",
    "ABSTAIN_NO_EVIDENCE",
    "Answer",
    "Citation",
    "answer",
    "answer_events",
    "retrieval_settings",
]
