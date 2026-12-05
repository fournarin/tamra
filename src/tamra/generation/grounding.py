"""Evidence, the prompt, and Gate 2 — records 003 and 013.

The streaming half of Gate 2 is :class:`CitationStream`. Gate 2's rule is "at
least one valid marker", so the moment one appears the answer is certain to
pass; until then it might not. The stream is therefore withheld until the first
valid marker and released from then on, and an answer that never cites
anything is never shown.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import Chunk
from tamra.retrieval.pipeline import Candidate

NO_ANSWER = "NO_ANSWER"

_MARKER = re.compile(r"\[\s*(\d+(?:\s*[,\uff0c]\s*\d+)*)\s*\]")
#: A tail that could still grow into a marker: ``[``, ``[1``, ``[1,``.
_PARTIAL = re.compile(r"\[[\d\s,\uff0c]*$")


@dataclass(frozen=True)
class Passage:
    number: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    text: str
    char_start: int
    char_end: int
    page_from: int | None
    page_to: int | None
    #: ``parent`` normally; ``child`` when the parent did not fit the budget.
    unit: Literal["parent", "child"]


async def build_evidence(
    session: AsyncSession,
    candidates: Sequence[Candidate],
    *,
    budget_bytes: int,
    max_passages: int,
) -> list[Passage]:
    """Expand children to parents, deduplicate, and pack in fused order.

    The budget is UTF-8 bytes: byte-level BPE and SentencePiece with byte
    fallback never emit a token shorter than a byte, so bytes bound tokens from
    above and the prompt cannot overflow (record 013). A parent that does not
    fit is replaced by the child that retrieved it, never truncated.
    """
    parent_ids = list(dict.fromkeys(c.hit.parent_id for c in candidates))
    rows = await session.scalars(select(Chunk).where(Chunk.id.in_(parent_ids)))
    parents = {row.id: row for row in rows}

    passages: list[Passage] = []
    used: set[uuid.UUID] = set()
    remaining = budget_bytes
    for candidate in candidates:
        if len(passages) == max_passages:
            break
        hit = candidate.hit
        if hit.parent_id in used:
            continue
        parent = parents.get(hit.parent_id)
        options: list[tuple[Literal["parent", "child"], str, int, int, int | None, int | None]] = []
        if parent is not None:
            options.append(
                (
                    "parent",
                    parent.text,
                    parent.char_start,
                    parent.char_end,
                    parent.page_from,
                    parent.page_to,
                )
            )
        options.append(
            ("child", hit.text, hit.char_start, hit.char_end, hit.page_from, hit.page_to)
        )
        for unit, text, start, end, page_from, page_to in options:
            size = len(text.encode())
            if size <= remaining:
                passages.append(
                    Passage(
                        number=len(passages) + 1,
                        chunk_id=parent.id if unit == "parent" and parent else hit.chunk_id,
                        document_id=hit.document_id,
                        document_title=hit.document_title,
                        text=text,
                        char_start=start,
                        char_end=end,
                        page_from=page_from,
                        page_to=page_to,
                        unit=unit,
                    )
                )
                remaining -= size
                used.add(hit.parent_id)
                break
    return passages


SYSTEM_PROMPT = f"""You answer questions about university academic regulations, using only the \
numbered passages you are given.

Rules:
1. Use only what the passages state. Never use outside knowledge.
2. End every sentence with the number of the passage it came from, in square brackets, \
for example [1] or [2][3].
3. The passages may come from different universities. Say which university your answer \
applies to. If the question asks about a university that no passage is from, reply with \
exactly {NO_ANSWER}.
4. If the passages do not contain the answer, reply with exactly {NO_ANSWER}.
5. Answer in the language of the question. Be brief."""


def build_prompt(question: str, passages: Sequence[Passage]) -> str:
    blocks = []
    for passage in passages:
        where = f"page {passage.page_from}" if passage.page_from else "page ?"
        blocks.append(f"[{passage.number}] ({passage.document_title}, {where})\n{passage.text}")
    return "Passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"


def clean_markers(text: str, count: int) -> tuple[str, list[int]]:
    """Drop markers outside ``1..count`` from the text; return it and the valid ones.

    A fabricated marker is removed from the text as well as from the citation
    list, so a reader never sees a chip that leads nowhere (record 013).
    """
    found: list[int] = []

    def replace(match: re.Match[str]) -> str:
        numbers = [int(n) for n in re.split(r"\s*[,\uff0c]\s*", match.group(1))]
        valid = [n for n in numbers if 1 <= n <= count]
        found.extend(valid)
        return "".join(f"[{n}]" for n in valid)

    return _MARKER.sub(replace, text), found


@dataclass
class StreamEvent:
    kind: Literal["text", "citation"]
    text: str = ""
    marker: int = 0


class CitationStream:
    """Gate 2, applied while the answer streams."""

    def __init__(self, count: int) -> None:
        self._count = count
        self._raw = ""
        self._cursor = 0
        self._held = ""
        self.released = False
        self.markers: list[int] = []
        self.text = ""

    def feed(self, piece: str) -> list[StreamEvent]:
        self._raw += piece
        tail = _PARTIAL.search(self._raw, self._cursor)
        safe = tail.start() if tail and len(self._raw) - tail.start() < 24 else len(self._raw)
        return self._process(safe)

    def finish(self) -> list[StreamEvent]:
        return self._process(len(self._raw))

    @property
    def declined(self) -> bool:
        return NO_ANSWER in self._raw

    def _process(self, end: int) -> list[StreamEvent]:
        segment, self._cursor = self._raw[self._cursor : end], end
        cleaned, markers = clean_markers(segment, self._count)
        events: list[StreamEvent] = []
        new = [m for m in markers if m not in self.markers]
        self.markers.extend(new)

        if not self.released:
            self._held += cleaned
            # A refusal that also cites something is still a refusal.
            if markers and not self._held.lstrip().startswith(NO_ANSWER):
                self.released = True
                cleaned, self._held = self._held, ""
            else:
                return []
        self.text += cleaned
        if cleaned:
            events.append(StreamEvent("text", text=cleaned))
        events.extend(StreamEvent("citation", marker=m) for m in new)
        return events


__all__ = [
    "NO_ANSWER",
    "SYSTEM_PROMPT",
    "CitationStream",
    "Passage",
    "StreamEvent",
    "build_evidence",
    "build_prompt",
    "clean_markers",
]
