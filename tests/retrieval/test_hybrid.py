"""Hybrid retrieval over the real corpus with the real model — issue #14.

These need the embedding model, so they run where record 009's measurements
run: in CI, where the model is cached, and locally with TAMRA_TEST_REAL_MODEL=1.
"""

import os
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from tamra.core.config import get_settings
from tamra.db.models import Document
from tamra.embedding.fastembed import FastEmbedProvider
from tamra.eval.scoring import clause_span, overlaps
from tamra.ingest.pipeline import load_artifact, run_job
from tamra.ingest.service import submit
from tamra.retrieval.pipeline import RetrievalSettings, retrieve
from tamra.retrieval.store import PgVectorStore
from tamra.storage import storage_at

pytestmark = pytest.mark.skipif(
    os.environ.get("TAMRA_TEST_REAL_MODEL") != "1",
    reason="needs the embedding model; set TAMRA_TEST_REAL_MODEL=1",
)

CORPUS = Path("data/corpus")
HYBRID = RetrievalSettings()
DENSE_ONLY = replace(HYBRID, lexical_limit=0)


@pytest.fixture
async def indexed(db_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[dict]:  # type: ignore[type-arg]
    provider = FastEmbedProvider(
        model=get_settings().embedding_model, cache_dir=str(get_settings().model_cache_dir)
    )
    storage = storage_at(tmp_path)
    maker = async_sessionmaker(db_engine, expire_on_commit=False)
    docs = {}
    for path in sorted(CORPUS.glob("*-regulation.md")):
        async with maker() as session:
            result = await submit(
                session, storage, data=path.read_bytes(), filename=path.name, mime="text/markdown"
            )
        assert result.job is not None
        assert (
            await run_job(result.job.id, engine=db_engine, storage=storage, provider=provider)
            == "ready"
        )
        async with maker() as session:
            document = await session.get(Document, result.document.id)
        assert document is not None
        artifact = await load_artifact(storage, document)
        docs[path.name.split("-")[0]] = (result.document.id, artifact.text)
    yield {"docs": docs, "provider": provider, "maker": maker}


def _is(candidate, doc, clause: str) -> bool:  # type: ignore[no-untyped-def]
    document_id, text = doc
    span = clause_span(text, clause)
    assert span is not None
    hit = candidate.hit
    return hit.document_id == document_id and overlaps((hit.char_start, hit.char_end), span)


async def test_a_clause_reference_is_found_by_hybrid_and_missed_by_dense(indexed: dict) -> None:  # type: ignore[type-arg]
    """`ข้อ 28` exists only in Silathong's regulation. The composite `ข้อ28`
    matches it exactly; to the embedding model it is a short string much like
    every other clause number (records 004, 006)."""
    async with indexed["maker"]() as session:
        store = PgVectorStore(session)
        hybrid = await retrieve("ข้อ 28", store=store, provider=indexed["provider"], settings=HYBRID)
        dense = await retrieve(
            "ข้อ 28", store=store, provider=indexed["provider"], settings=DENSE_ONLY
        )
    silathong = indexed["docs"]["silathong"]

    # In the fused set, which is what reaches the generator. Its exact rank sits
    # among near-ties and moved between a laptop (5th) and CI (below 5th).
    assert any(_is(c, silathong, "ข้อ 28") for c in hybrid.candidates)
    # Not merely ranked lower: absent from everything dense search returned.
    assert not any(_is(c, silathong, "ข้อ 28") for c in dense.candidates)
    # Measured, and a known limitation rather than a goal: lexical search alone
    # ranks this clause first and fusion moves it well down, because RRF with k = 60
    # lets chunks both retrievers half-agree on outrank one strong lexical hit.
    # Changing k is a retrieval change and needs the harness's sweep, not a test.


async def test_near_duplicate_clauses_from_each_institution_are_all_retrieved(
    indexed: dict,  # type: ignore[type-arg]
) -> None:
    """The same rule at three universities, under three different clause
    numbers — a wrong-institution answer is fluent, cited, and wrong (record 004)."""
    async with indexed["maker"]() as session:
        result = await retrieve(
            "นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่ากี่หน่วยกิตในแต่ละภาคการศึกษา",
            store=PgVectorStore(session),
            provider=indexed["provider"],
            settings=HYBRID,
        )
    docs = indexed["docs"]
    expected = {"tharawadi": "ข้อ 8", "silathong": "ข้อ 12", "wanalai": "ข้อ 10"}
    found = {
        name
        for name, clause in expected.items()
        if any(_is(c, docs[name], clause) for c in result.candidates)
    }

    assert found == set(expected)
    titles = {c.hit.document_title for c in result.candidates}
    assert len(titles) == 3  # distinguishable by document, not only by content


async def test_an_out_of_domain_question_scores_below_an_in_domain_one(indexed: dict) -> None:  # type: ignore[type-arg]
    """The property Gate 1's floor depends on, independent of where it is set."""
    async with indexed["maker"]() as session:
        store = PgVectorStore(session)
        inside = await retrieve(
            "มหาวิทยาลัยศิลาทองเก็บค่าปรับลงทะเบียนล่าช้าวันละเท่าไร",
            store=store,
            provider=indexed["provider"],
            settings=HYBRID,
        )
        outside = await retrieve(
            "วิธีทำต้มยำกุ้งให้อร่อย", store=store, provider=indexed["provider"], settings=HYBRID
        )
    assert inside.best_cosine is not None and outside.best_cosine is not None
    assert outside.best_cosine < get_settings().relevance_floor <= inside.best_cosine
