"""Tests for the invariants the schema is supposed to enforce.

These assert behaviour of the database, not of Python: a constraint that exists
in a model but was never written to a migration passes a unit test and fails in
production, which is the failure this file is here to prevent.
"""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tamra.db.models import Chunk, Document, DocumentStatus, ErrorKind, IngestJob, JobState


async def _document(session: AsyncSession, *, sha256: str | None = None) -> Document:
    document = Document(
        sha256=sha256 or uuid.uuid4().hex * 2,
        title="ข้อบังคับว่าด้วยการศึกษาระดับปริญญาตรี",
        filename="undergraduate-regulations.pdf",
        mime="application/pdf",
        storage_key="local/undergraduate-regulations.pdf",
        status=DocumentStatus.READY,
    )
    session.add(document)
    await session.flush()
    return document


async def _chunk(session: AsyncSession, document: Document, **kwargs: object) -> Chunk:
    defaults: dict[str, object] = {
        "document_id": document.id,
        "ordinal": 0,
        "text": "ข้อ 21 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิตต่อภาคการศึกษาปกติ",
        "token_count": 18,
        "char_start": 0,
        "char_end": 62,
    }
    chunk = Chunk(**{**defaults, **kwargs})  # type: ignore[arg-type]
    session.add(chunk)
    await session.flush()
    return chunk


class TestDocument:
    async def test_identical_content_cannot_be_indexed_twice(self, session: AsyncSession) -> None:
        digest = "a" * 64
        await _document(session, sha256=digest)

        with pytest.raises(IntegrityError):
            await _document(session, sha256=digest)

    async def test_status_outside_the_state_machine_is_rejected(
        self, session: AsyncSession
    ) -> None:
        document = await _document(session)

        with pytest.raises(IntegrityError):
            await session.execute(
                sa.update(Document).where(Document.id == document.id).values(status="almost")
            )


class TestChunk:
    async def test_a_chunk_cannot_be_its_own_parent(self, session: AsyncSession) -> None:
        document = await _document(session)
        chunk = await _chunk(session, document)

        with pytest.raises(IntegrityError):
            await session.execute(
                sa.update(Chunk).where(Chunk.id == chunk.id).values(parent_id=chunk.id)
            )

    async def test_an_empty_span_is_rejected(self, session: AsyncSession) -> None:
        document = await _document(session)

        with pytest.raises(IntegrityError):
            await _chunk(session, document, char_start=10, char_end=10)

    async def test_parent_ordinals_are_unique_within_a_document(
        self, session: AsyncSession
    ) -> None:
        document = await _document(session)
        await _chunk(session, document, ordinal=0)

        with pytest.raises(IntegrityError):
            await _chunk(session, document, ordinal=0)

    async def test_a_child_may_reuse_an_ordinal_its_parent_uses(
        self, session: AsyncSession
    ) -> None:
        """Ordinals are unique per level, not per document.

        A plain UNIQUE over (document_id, parent_id, ordinal) would not catch
        duplicate parents at all, because NULLs compare as distinct. The two
        partial indexes exist for this case.
        """
        document = await _document(session)
        parent = await _chunk(session, document, ordinal=0)

        child = await _chunk(session, document, ordinal=0, parent_id=parent.id)

        assert child.parent_id == parent.id

    async def test_deleting_a_document_removes_its_chunks(self, session: AsyncSession) -> None:
        document = await _document(session)
        await _chunk(session, document)

        await session.execute(sa.delete(Document).where(Document.id == document.id))

        remaining = await session.scalar(
            sa.select(sa.func.count()).select_from(Chunk).where(Chunk.document_id == document.id)
        )
        assert remaining == 0


class TestThaiLexicalIndex:
    """The reason ``lexeme_source`` exists at all — design record 002."""

    THAI = "การลงทะเบียนเรียนล่าช้า"

    async def test_unsegmented_thai_collapses_to_a_single_token(
        self, session: AsyncSession
    ) -> None:
        """Establishes the problem the schema works around.

        Thai has no inter-word spaces and Postgres ships no Thai
        configuration, so the phrase becomes one lexeme and a search for any
        word inside it finds nothing.
        """
        lexemes = await session.scalar(
            sa.select(
                sa.func.array_length(
                    sa.func.tsvector_to_array(sa.func.to_tsvector("simple", self.THAI)), 1
                )
            )
        )
        assert lexemes == 1

        matched = await session.scalar(
            sa.select(
                sa.func.to_tsvector("simple", self.THAI).op("@@")(
                    sa.func.plainto_tsquery("simple", "ลงทะเบียน")
                )
            )
        )
        assert matched is False

    async def test_segmented_thai_is_searchable_by_word(self, session: AsyncSession) -> None:
        """And that pre-segmenting into ``lexeme_source`` fixes it."""
        document = await _document(session)
        await _chunk(
            session,
            document,
            text=self.THAI,
            lexeme_source="การ ลงทะเบียน เรียน ล่าช้า",
        )

        hits = await session.scalar(
            sa.select(sa.func.count())
            .select_from(Chunk)
            .where(
                Chunk.document_id == document.id,
                Chunk.tsv.op("@@")(sa.func.plainto_tsquery("simple", "ลงทะเบียน")),
            )
        )
        assert hits == 1

    async def test_the_generated_column_tracks_its_source(self, session: AsyncSession) -> None:
        """``tsv`` is computed by Postgres, so it cannot drift from the text."""
        document = await _document(session)
        chunk = await _chunk(session, document, lexeme_source="หน่วย กิต")

        await session.execute(
            sa.update(Chunk).where(Chunk.id == chunk.id).values(lexeme_source="คะแนน เฉลี่ย สะสม")
        )

        hits = await session.scalar(
            sa.select(sa.func.count())
            .select_from(Chunk)
            .where(Chunk.tsv.op("@@")(sa.func.plainto_tsquery("simple", "คะแนน")))
        )
        assert hits == 1


class TestIngestJob:
    async def test_a_retried_upload_cannot_start_a_second_job(self, session: AsyncSession) -> None:
        document = await _document(session)
        for _ in range(2):
            session.add(IngestJob(document_id=document.id, idempotency_key="upload-1"))

        with pytest.raises(IntegrityError):
            await session.flush()

    async def test_a_failed_job_must_say_why(self, session: AsyncSession) -> None:
        """Without a kind, a failure would take the retry path meant for
        transient errors — so the database refuses to record one."""
        document = await _document(session)
        session.add(
            IngestJob(
                document_id=document.id,
                idempotency_key=str(uuid.uuid4()),
                state=JobState.FAILED,
            )
        )

        with pytest.raises(IntegrityError):
            await session.flush()

    async def test_a_failed_job_with_a_kind_is_accepted(self, session: AsyncSession) -> None:
        document = await _document(session)
        job = IngestJob(
            document_id=document.id,
            idempotency_key=str(uuid.uuid4()),
            state=JobState.FAILED,
            error_kind=ErrorKind.PERMANENT,
            error_detail="encrypted pdf",
        )
        session.add(job)
        await session.flush()

        assert job.error_kind == ErrorKind.PERMANENT

    async def test_progress_outside_the_range_is_rejected(self, session: AsyncSession) -> None:
        document = await _document(session)

        with pytest.raises(IntegrityError):
            session.add(
                IngestJob(
                    document_id=document.id,
                    idempotency_key=str(uuid.uuid4()),
                    progress=101,
                )
            )
            await session.flush()
