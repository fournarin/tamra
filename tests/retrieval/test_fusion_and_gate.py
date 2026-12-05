"""RRF and Gate 1 as pure functions — records 003 and 012."""

import uuid

from tamra.retrieval.pipeline import fuse, gate_one, prepare
from tamra.retrieval.store import Hit, to_tsquery_text


def _hit(name: str, cosine: float = 0.5) -> Hit:
    return Hit(
        chunk_id=uuid.uuid5(uuid.NAMESPACE_DNS, name),
        document_id=uuid.uuid4(),
        document_title="t",
        parent_id=uuid.uuid4(),
        text=name,
        char_start=0,
        char_end=1,
        page_from=1,
        page_to=1,
        cosine=cosine,
    )


def test_agreement_between_retrievers_outranks_either_alone() -> None:
    a, b, c = _hit("a"), _hit("b"), _hit("c")
    fused = fuse([a, b], [c, b], k=60, limit=10)
    assert fused[0].hit.text == "b"
    assert fused[0].rrf == 2 / 62
    assert (fused[0].dense_rank, fused[0].lexical_rank) == (2, 2)


def test_fusion_truncates_to_the_limit() -> None:
    hits = [_hit(str(n)) for n in range(30)]
    assert len(fuse(hits, [], k=60, limit=20)) == 20


def test_the_rrf_score_cannot_tell_relevant_from_irrelevant() -> None:
    """Why Gate 1 does not read it (record 012): the top score is the same
    whether the passage matches the question or not."""
    relevant, irrelevant = _hit("r", cosine=0.9), _hit("i", cosine=0.1)
    assert (
        fuse([relevant], [relevant], k=60, limit=1)[0].rrf
        == fuse([irrelevant], [irrelevant], k=60, limit=1)[0].rrf
    )


def test_gate_one_reads_the_best_cosine_not_the_top_rank() -> None:
    fused = fuse([_hit("a", 0.2), _hit("b", 0.7)], [], k=60, limit=10)
    assert gate_one(fused, 0.6) == (True, 0.7)
    assert gate_one(fused, 0.71) == (False, 0.7)


def test_gate_one_abstains_on_nothing() -> None:
    assert gate_one([], 0.0) == (False, None)


def test_the_stoplist_applies_to_the_query_only_and_never_empties_it() -> None:
    prepared = prepare("ข้อ 21 ของมหาวิทยาลัย")
    assert "ข้อ21" in prepared.terms and "ของ" not in prepared.terms
    assert "ของ" in prepared.stopped and "ของ" in prepared.tokens
    assert prepare("ที่ของ").terms  # all stopwords: falls back to searching them


def test_tsquery_terms_are_quoted_so_operators_stay_literal() -> None:
    assert to_tsquery_text(["ข้อ21", "a|b", "it's"], "or") == "'ข้อ21' | 'a|b' | 'it''s'"
    assert to_tsquery_text(["x", "y"], "and") == "'x' & 'y'"
