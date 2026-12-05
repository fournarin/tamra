"""Pins the measurements record 009 was written from.

Every claim here was measured while writing that record, and each one
contradicted something the repository asserted. They are pinned so that a model
or runtime change makes the record stale *loudly* rather than leaving it
describing a system that no longer behaves that way.

**These download the model.** CI runs them: the workflow caches the model
directory and sets ``TAMRA_TEST_REAL_MODEL=1``, so a model or runtime change
turns the build red. Locally they are skipped unless that variable is set,
purely so a first ``pytest`` does not start with a 220 MB download.
"""

import math
import os

import pytest

from tamra.core.config import get_settings
from tamra.embedding.fastembed import DIMENSIONS, FastEmbedProvider

pytestmark = pytest.mark.skipif(
    os.environ.get("TAMRA_TEST_REAL_MODEL") != "1",
    reason="downloads a 220 MB model; set TAMRA_TEST_REAL_MODEL=1 to run",
)

DEFAULT = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


@pytest.fixture(scope="module")
def provider() -> FastEmbedProvider:
    return FastEmbedProvider(model=DEFAULT, cache_dir=str(get_settings().model_cache_dir))


def test_the_declared_width_is_the_width_it_emits(provider: FastEmbedProvider) -> None:
    """The table is read before the model is downloaded, so it can be wrong
    without anything noticing until a write fails."""
    vector = provider.embed_passages(["ข้อ 21 นักศึกษาต้องลงทะเบียนเรียน"])[0]

    assert len(vector) == DIMENSIONS[DEFAULT] == 384


def test_what_the_model_returns_is_not_unit_length(provider: FastEmbedProvider) -> None:
    """The claim the schema comment got wrong.

    If this ever starts failing, the model began normalising and the note in
    record 009 about `vector_ip_ops` no longer describes a trap.
    """
    raw = next(iter(provider._model.embed(["ข้อ 21 นักศึกษาต้องลงทะเบียนเรียน"])))

    assert not math.isclose(float((raw**2).sum() ** 0.5), 1.0, rel_tol=1e-3)


def test_the_provider_hands_back_unit_vectors_anyway(provider: FastEmbedProvider) -> None:
    for vector in provider.embed_passages(["ข้อ 21", "ข้อ 22 การเพิ่มและถอนรายวิชา"]):
        assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-6)


def test_the_input_limit_is_below_the_budget_two_records_carried(
    provider: FastEmbedProvider,
) -> None:
    """128, against the 300-token children records 002 and 008 assumed.

    This is the measurement record 009 exists for. A child sized to 300 would be
    truncated and its vector would describe a prefix.
    """
    assert provider.max_input_tokens == 128


def test_thai_costs_more_model_tokens_than_the_segmenter_counts(
    provider: FastEmbedProvider,
) -> None:
    """Record 008's placeholder counter is optimistic in the direction that
    truncates — measured at 1.2 to 1.5 times under."""
    from tamra.text import segment

    clause = "ข้อ 21 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิตต่อภาคการศึกษาปกติ"

    assert provider.count_tokens(clause) > len(segment(clause))


def test_the_profile_names_model_width_and_runtime(provider: FastEmbedProvider) -> None:
    profile = provider.profile

    assert profile.startswith("paraphrase-multilingual-MiniLM-L12-v2/384/fastembed-")


def test_it_ranks_the_right_clause_first(provider: FastEmbedProvider) -> None:
    """A smoke test, not evidence of retrieval quality — Phase 2 is where that
    becomes a number. It is here to catch a profile swapped for one that cannot
    read Thai at all, which is otherwise visible only as poor answers."""
    passages = [
        "ข้อ 21 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิตต่อภาคการศึกษาปกติ",
        "ข้อ 22 การเพิ่มและถอนรายวิชาให้เป็นไปตามปฏิทินการศึกษา",
        "The quick brown fox jumps over the lazy dog",
    ]
    vectors = provider.embed_passages(passages)
    query = provider.embed_query("นักศึกษาต้องลงทะเบียนกี่หน่วยกิต")

    scores = [sum(a * b for a, b in zip(vector, query, strict=True)) for vector in vectors]

    assert scores.index(max(scores)) == 0
    assert scores[2] == min(scores)


def test_counting_is_not_capped_at_the_input_limit(provider: FastEmbedProvider) -> None:
    """The model's tokenizer truncates, so counting with it returned exactly 128
    for any long text — and the chunker could never see an oversize child."""
    long = "นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิต " * 40

    assert provider.count_tokens(long) > provider.max_input_tokens


def test_counting_does_not_disturb_the_model_truncation(provider: FastEmbedProvider) -> None:
    long = "ข้อ 21 " * 400
    provider.count_tokens(long)

    assert len(provider.embed_passages([long])[0]) == 384
    assert provider.max_input_tokens == 128
