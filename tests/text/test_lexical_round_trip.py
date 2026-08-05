"""The failure the shared entry point exists to prevent.

Segment at ingest and not at query — or segment differently on the two sides —
and every lexical search returns nothing, with no exception raised and no
component reporting a fault. A unit test over a token list cannot see it,
because both sides are individually correct. Only a round trip through a real
``tsvector`` can.

These run against Postgres for the same reason ``tests/db`` does: the behaviour
under test is the text search configuration's, not Python's.
"""

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import Chunk, Document, DocumentStatus
from tamra.text import SEGMENTER_VERSION, to_lexeme_source


async def _indexed(session: AsyncSession, text: str, *, lexeme_source: str) -> Document:
    """Index one chunk, with `lexeme_source` supplied rather than derived.

    Taking it as an argument is what lets a test index text the way the broken
    version of this pipeline would have, and show that it finds nothing.
    """
    document = Document(
        sha256=f"{abs(hash(text)):064x}"[:64],
        title="ข้อบังคับว่าด้วยการศึกษาระดับปริญญาตรี",
        filename="regulations.pdf",
        mime="application/pdf",
        storage_key="local/regulations.pdf",
        status=DocumentStatus.READY,
        segmenter_version=SEGMENTER_VERSION,
    )
    session.add(document)
    await session.flush()

    session.add(
        Chunk(
            document_id=document.id,
            ordinal=0,
            text=text,
            token_count=len(text.split()),
            char_start=0,
            char_end=max(len(text), 1),
            lexeme_source=lexeme_source,
        )
    )
    await session.flush()
    return document


async def _hits(session: AsyncSession, document: Document, query: str) -> int:
    """Search the way ingest indexed — through the same entry point.

    `plainto_tsquery` gives conjunctive semantics. Whether the lexical half
    should be conjunctive, disjunctive, or weighted is a ranking decision that
    belongs to hybrid retrieval and needs evaluation numbers; what this asserts
    is only that the two sides agree on what a token is.
    """
    count = await session.scalar(
        sa.select(sa.func.count())
        .select_from(Chunk)
        .where(
            Chunk.document_id == document.id,
            Chunk.tsv.op("@@")(sa.func.plainto_tsquery("simple", to_lexeme_source(query))),
        )
    )
    return int(count or 0)


class TestBothSidesShareOneEntryPoint:
    async def test_a_thai_term_in_a_document_is_found_by_a_query_containing_it(
        self, session: AsyncSession
    ) -> None:
        text = "นักศึกษาที่ลงทะเบียนเรียนล่าช้าต้องชำระค่าปรับ"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "ลงทะเบียนเรียน") == 1

    async def test_the_same_holds_for_english_in_the_same_corpus(
        self, session: AsyncSession
    ) -> None:
        text = "นักศึกษาต้องมี GPA ไม่ต่ำกว่า 2.00"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "GPA") == 1

    async def test_indexing_without_segmenting_finds_nothing(self, session: AsyncSession) -> None:
        """The control, and the reason this module exists.

        Same text, same query, same entry point on the query side — but indexed
        raw. Postgres makes the whole phrase one lexeme, so a search for a word
        inside it cannot match, and nothing anywhere reports a problem.
        """
        text = "นักศึกษาที่ลงทะเบียนเรียนล่าช้าต้องชำระค่าปรับ"
        document = await _indexed(session, text, lexeme_source=text)

        assert await _hits(session, document, "ลงทะเบียนเรียน") == 0


class TestClauseIdentifiersThroughTheIndex:
    """Record 006's encoding, verified where it has to hold: in a `tsvector`.

    The composite is the one token whose value depends on surviving the text
    search parser intact, and the notation record 005 first chose did not.
    """

    async def test_a_clause_query_matches_its_own_clause(self, session: AsyncSession) -> None:
        text = "ข้อ 21 นักศึกษาต้องลงทะเบียนไม่น้อยกว่าเก้าหน่วยกิต"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "ข้อ 21") == 1

    async def test_a_clause_query_does_not_match_the_clause_beside_it(
        self, session: AsyncSession
    ) -> None:
        """The case record 004 chose this corpus for: a wrong-clause answer is
        fluent, plausible, cited, and wrong."""
        text = "ข้อ 22 การเพิ่มและถอนรายวิชาให้เป็นไปตามปฏิทินการศึกษา"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "ข้อ 21") == 0

    async def test_a_sub_clause_is_not_matched_by_its_base(self, session: AsyncSession) -> None:
        text = "ข้อ 21.3 การลงทะเบียนข้ามสถาบัน"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "ข้อ 21.3") == 1
        assert await _hits(session, document, "ข้อ 21") == 0

    async def test_a_question_written_with_a_variant_still_finds_the_clause(
        self, session: AsyncSession
    ) -> None:
        """The document says ``ข้อ 21``; the reader types ``ข้อที่ ๒๑``."""
        text = "ข้อ 21 นักศึกษาต้องลงทะเบียนไม่น้อยกว่าเก้าหน่วยกิต"
        document = await _indexed(session, text, lexeme_source=to_lexeme_source(text))

        assert await _hits(session, document, "ข้อที่ ๒๑") == 1

    async def test_the_composite_reaches_the_index_as_one_lexeme(
        self, session: AsyncSession
    ) -> None:
        """Record 006 in one assertion.

        Under the superseded notation this returned two lexemes — the same two
        the parts already contribute — and the composite was unmatchable while
        every test above still passed on phrase adjacency alone.
        """
        lexemes = await session.scalar(
            sa.select(
                sa.func.tsvector_to_array(sa.func.to_tsvector("simple", to_lexeme_source("ข้อ 21")))
            )
        )

        assert "ข้อ21" in lexemes
