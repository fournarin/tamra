"""Cutting a parsed document into parents and children — design record 008.

Everything here works in **spans** into the artifact text. A chunk's ``text`` is
sliced from its offsets at the very end, never carried alongside them.

That inversion is the whole point. A chunker that assembles strings and then
computes offsets to match reads perfectly well and drifts the moment anything
trims, rejoins, or normalises on the way — and the resulting citation lands a
few characters off, which looks exactly as trustworthy as one that is right.
Producing spans makes the contract in record 008 structural instead of a rule
to remember:

    artifact.text[chunk.char_start : chunk.char_end] == chunk.text
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

#: Headings. Deliberately narrower than the clause markers in
#: :mod:`tamra.text.preprocess`: `วรรค` and `อนุมาตรา` appear mid sentence, and
#: treating them as headings would split inside the sentence that cites them.
HEADING_MARKERS = ("หมวด", "ข้อ", "มาตรา", "ภาค", "ตอน", "ลักษณะ")

_THAI_HEADING = re.compile(rf"^\s*(?:{'|'.join(HEADING_MARKERS)})\s*\d+(?:\.\d+)*\b")

#: Markers that *title* a section rather than carry its text. Thai legal
#: drafting puts a clause's words on the same line as `ข้อ 21`, so a `ข้อ` unit
#: is self-contained; `หมวด 2 การลงทะเบียนเรียน` is a title whose body is the
#: clauses beneath it, and a chunk holding only that retrieves for the chapter
#: and answers with nothing.
_TITLE_MARKERS = ("หมวด", "ภาค", "ลักษณะ", "ตอน")
_THAI_TITLE = re.compile(rf"^\s*(?:{'|'.join(_TITLE_MARKERS)})\s*\d+(?:\.\d+)*\b")
_MARKDOWN_HEADING = re.compile(r"^\s*#{1,6}\s+\S")
_PIPE_ROW = re.compile(r"^\s*\|.*\|\s*$")
#: A column gap: non-space, two or more spaces, non-space. Record 008 requires
#: two of them on a line — three columns — because one gap is indistinguishable
#: from a double space in ordinary prose.
_COLUMN_GAP = re.compile(r"\S {2,}(?=\S)")

Span = tuple[int, int]
TokenCounter = Callable[[str], int]


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    char_start: int
    char_end: int
    text: str
    token_count: int
    #: ``None`` on a parent. On a child, the ordinal of the parent containing it.
    parent_ordinal: int | None = None


@dataclass(frozen=True)
class Chunked:
    parents: list[Chunk]
    children: list[Chunk]

    def all(self) -> list[Chunk]:
        return [*self.parents, *self.children]


def chunk(
    text: str,
    *,
    count_tokens: TokenCounter,
    parent_tokens: int = 1200,
    child_tokens: int = 300,
) -> Chunked:
    """Cut ``text`` into parents and the children nested inside them.

    ``count_tokens`` is supplied rather than imported: record 008 denominates
    the budget in the embedding model's tokens, and a chunker that loaded a
    tokenizer could not be tested without one.
    """
    units = _units(text)
    if not units:
        return Chunked(parents=[], children=[])

    parents: list[Chunk] = []
    children: list[Chunk] = []

    for ordinal, span in enumerate(_group(units, text, parent_tokens, count_tokens, tables=True)):
        parents.append(_chunk(span, text, ordinal, count_tokens))
        # Clipped, not filtered. A parent may cover part of a unit — a clause
        # longer than the parent budget is split across several — and filtering
        # for units that fit entirely inside would leave those parents with no
        # children at all, which is a document that is stored and unretrievable.
        inner = _clip(units, span, text)
        for index, child_span in enumerate(
            _group(inner, text, child_tokens, count_tokens, tables=False)
        ):
            children.append(_chunk(child_span, text, index, count_tokens, parent=ordinal))

    return Chunked(parents=parents, children=children)


def _chunk(
    span: Span, text: str, ordinal: int, count: TokenCounter, *, parent: int | None = None
) -> Chunk:
    body = text[span[0] : span[1]]
    return Chunk(
        ordinal=ordinal,
        char_start=span[0],
        char_end=span[1],
        text=body,
        token_count=count(body),
        parent_ordinal=parent,
    )


@dataclass(frozen=True)
class _Unit:
    """One indivisible-by-preference block: a paragraph, or a table."""

    span: Span
    lines: list[Span]
    is_title_only: bool
    is_table: bool
    starts_section: bool


def _units(text: str) -> list[_Unit]:
    """Split into paragraphs, splitting again wherever a heading begins.

    A heading that appears without a blank line before it still starts a unit —
    a regulation that runs `ข้อ 21` straight on from the previous clause is
    ordinary, and treating the pair as one block would put a boundary nowhere
    useful.
    """
    units: list[_Unit] = []
    for block in _paragraphs(text):
        for lines in _split_at_headings(block, text):
            units.append(
                _Unit(
                    span=(lines[0][0], lines[-1][1]),
                    lines=lines,
                    is_title_only=all(_is_title(text[s:e]) for s, e in lines),
                    is_table=_is_table(lines, text),
                    starts_section=_is_heading(text[lines[0][0] : lines[0][1]]),
                )
            )
    return units


def _clip(units: Sequence[_Unit], span: Span, text: str) -> list[_Unit]:
    """The units of ``text``, cut down to what lies inside ``span``."""
    low, high = span
    clipped: list[_Unit] = []
    for unit in units:
        lines = [
            (max(start, low), min(end, high))
            for start, end in unit.lines
            if start < high and end > low
        ]
        lines = [line for line in lines if line[1] > line[0]]
        if not lines:
            continue
        clipped.append(
            _Unit(
                span=(lines[0][0], lines[-1][1]),
                lines=lines,
                is_title_only=all(_is_title(text[s:e]) for s, e in lines),
                is_table=_is_table(lines, text),
                # Only if the heading itself survived the clip. A tail of a
                # clause is not the start of a section, and treating it as one
                # would break a child off at a place no heading introduces.
                starts_section=unit.starts_section and lines[0][0] == unit.lines[0][0],
            )
        )
    return clipped


def _paragraphs(text: str) -> list[list[Span]]:
    """Runs of non-blank lines, as line spans. Blank lines belong to nothing."""
    blocks: list[list[Span]] = []
    current: list[Span] = []
    cursor = 0
    for line in text.split("\n"):
        span = (cursor, cursor + len(line))
        cursor += len(line) + 1
        if line.strip():
            current.append(span)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def _split_at_headings(lines: list[Span], text: str) -> list[list[Span]]:
    groups: list[list[Span]] = []
    current: list[Span] = []
    for span in lines:
        if current and _is_heading(text[span[0] : span[1]]):
            groups.append(current)
            current = []
        current.append(span)
    if current:
        groups.append(current)
    return groups


def _is_heading(line: str) -> bool:
    return bool(_MARKDOWN_HEADING.match(line) or _THAI_HEADING.match(line))


def _is_title(line: str) -> bool:
    """A heading that introduces text rather than containing it."""
    return bool(_MARKDOWN_HEADING.match(line) or _THAI_TITLE.match(line))


def _is_table(lines: Sequence[Span], text: str) -> bool:
    """Two or more consecutive rows of the same tabular shape.

    A single row is a coincidence; two is a layout. Record 008 accepts that a
    run of short centre-aligned lines will be read as columns — the cost is a
    chunk larger than it needed to be, which the parent budget absorbs.
    """
    if len(lines) < 2:
        return False
    bodies = [text[s:e] for s, e in lines]
    return all(_PIPE_ROW.match(body) for body in bodies) or all(
        len(_COLUMN_GAP.findall(body)) >= 2 for body in bodies
    )


def _group(
    units: Sequence[_Unit],
    text: str,
    budget: int,
    count: TokenCounter,
    *,
    tables: bool,
) -> list[Span]:
    """Pack units into spans of at most ``budget`` tokens.

    ``tables`` keeps a table block whole. It is set for parents and not for
    children: record 002 wanted large parents so that a rate table reaches the
    model in one piece, and children exist to be retrieved — parent expansion
    puts the table back together before anything is generated from it.
    """
    groups: list[Span] = []
    open_span: Span | None = None

    for unit in units:
        for piece in _fit(unit, text, budget, count, atomic=tables and unit.is_table):
            if open_span is None:
                open_span = piece
                continue

            merged = (open_span[0], piece[1])
            # A section boundary always closes a chunk, and a heading with no
            # body never closes one: it travels forward to the text it
            # introduces, or a chunk ends on a bare heading and retrieves for a
            # clause whose words it does not contain.
            wants_break = unit.starts_section and not _only_titles(open_span, units, text)
            if wants_break or count(text[merged[0] : merged[1]]) > budget:
                groups.append(open_span)
                open_span = piece
            else:
                open_span = merged

    if open_span is not None:
        groups.append(open_span)
    return groups


def _only_titles(span: Span, units: Sequence[_Unit], text: str) -> bool:
    """Whether everything packed so far is titles waiting for a body."""
    covered = [unit for unit in units if span[0] <= unit.span[0] and unit.span[1] <= span[1]]
    return bool(covered) and all(unit.is_title_only for unit in covered)


def _fit(unit: _Unit, text: str, budget: int, count: TokenCounter, *, atomic: bool) -> list[Span]:
    """Reduce one unit to pieces that fit, down record 008's ladder.

    paragraph → line → hard cut. Fixed rather than adaptive, so that how far a
    document falls is a statistic rather than an impression.
    """
    if atomic or count(text[unit.span[0] : unit.span[1]]) <= budget:
        return [unit.span]

    pieces: list[Span] = []
    for line in unit.lines:
        if count(text[line[0] : line[1]]) <= budget:
            pieces.append(line)
        else:
            pieces.extend(_cut(line, text, budget, count))
    return _merge(pieces, text, budget, count)


def _cut(line: Span, text: str, budget: int, count: TokenCounter) -> list[Span]:
    """The last rung: split a single line at whitespace.

    A chunk that cannot be embedded is worse than one cut at an awkward place —
    the embedder would truncate it silently and the vector would represent a
    prefix while the row claimed the passage.
    """
    body = text[line[0] : line[1]]
    # The fallback is written as a clamp rather than an early return: callers
    # only reach here for a line over budget, so a line with no words would
    # need a counter that charges for whitespace, and an unreachable branch is
    # worse than an expression that cannot be wrong.
    words = [(m.start(), m.end()) for m in re.finditer(r"\S+", body)] or [(0, len(body))]

    pieces: list[Span] = []
    start = words[0][0]
    end = words[0][1]
    for word_start, word_end in words[1:]:
        if count(body[start:word_end]) > budget:
            pieces.append((line[0] + start, line[0] + end))
            start = word_start
        end = word_end
    pieces.append((line[0] + start, line[0] + end))
    return pieces


def _merge(pieces: Sequence[Span], text: str, budget: int, count: TokenCounter) -> list[Span]:
    merged: list[Span] = []
    for piece in pieces:
        if merged and count(text[merged[-1][0] : piece[1]]) <= budget:
            merged[-1] = (merged[-1][0], piece[1])
        else:
            merged.append(piece)
    return merged


__all__ = ["HEADING_MARKERS", "Chunk", "Chunked", "TokenCounter", "chunk"]
