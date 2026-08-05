"""The embedding provider — design record 009.

Two of these tests exist because measuring the model contradicted what the
repository asserted: the vectors it returns are not unit length, and its input
limit is well under the chunk budget two earlier records carried. Both failures
are silent — the first ranks correctly today and wrongly after an index change
nobody thinks twice about, the second truncates a passage and returns a vector
for its prefix.

The model is not downloaded here. What is under test is the contract around it:
normalisation, prefixes, batching, and the width check. `tests/embedding/
test_fastembed.py` is the one that pays for the download, and it is marked.
"""

import math

import pytest

from tamra.embedding import (
    DimensionMismatch,
    EmbeddingProvider,
    embed_in_batches,
    normalise,
)
from tamra.embedding.fake import FakeProvider


class TestNormalisation:
    """Record 009: measured norms of 3.34 to 5.39 from the real model.

    `vector_cosine_ops` divides by the norm, so nothing is wrong today. The
    cost lands on whoever switches to `vector_ip_ops` for speed, which is
    correct only on unit vectors and otherwise ranks by magnitude.
    """

    def test_a_vector_comes_back_unit_length(self) -> None:
        assert math.isclose(sum(v * v for v in normalise([3.0, 4.0])), 1.0, rel_tol=1e-9)

    def test_direction_is_preserved(self) -> None:
        assert normalise([3.0, 4.0]) == pytest.approx([0.6, 0.8])

    def test_an_already_unit_vector_is_unchanged(self) -> None:
        assert normalise([1.0, 0.0]) == pytest.approx([1.0, 0.0])

    def test_a_zero_vector_is_refused_rather_than_producing_nan(self) -> None:
        """Dividing by zero here would store NaNs, and a NaN vector compares
        equal-ish to everything the index is asked about."""
        with pytest.raises(ValueError):
            normalise([0.0, 0.0])

    def test_the_provider_normalises_what_the_model_returns(self) -> None:
        provider = FakeProvider(dimensions=4, scale=7.0)

        for vector in provider.embed_passages(["ข้อ 21", "ข้อ 22"]):
            assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-6)


class TestPrefixes:
    """Record 005's failure, one layer along.

    E5 needs `query:` and `passage:` and degrades without them; the default
    model needs neither. Prefix one side and not the other and every search gets
    worse with nothing raising.
    """

    def test_passages_and_queries_take_different_prefixes(self) -> None:
        provider = FakeProvider(dimensions=4, query_prefix="query: ", passage_prefix="passage: ")

        provider.embed_passages(["ข้อ 21"])
        provider.embed_query("ข้อ 21")

        assert provider.seen == ["passage: ข้อ 21", "query: ข้อ 21"]

    def test_a_profile_without_prefixes_sends_the_text_through_unchanged(self) -> None:
        provider = FakeProvider(dimensions=4)

        provider.embed_passages(["ข้อ 21"])
        provider.embed_query("ข้อ 21")

        assert provider.seen == ["ข้อ 21", "ข้อ 21"]

    def test_the_same_text_embeds_differently_as_query_and_as_passage(self) -> None:
        provider = FakeProvider(dimensions=8, query_prefix="query: ", passage_prefix="passage: ")

        as_passage = provider.embed_passages(["ข้อ 21"])[0]
        as_query = provider.embed_query("ข้อ 21")

        assert as_passage != as_query


class TestTheWidthCheck:
    """Record 009: fail at the boundary, not at the far end of a batch.

    pgvector rejects a wrong-width vector anyway, with an error naming a row
    rather than the profile that produced it — and by then part of the document
    is already written.
    """

    def test_a_vector_of_the_wrong_width_is_refused(self) -> None:
        provider = FakeProvider(dimensions=8)

        with pytest.raises(DimensionMismatch) as raised:
            provider.check_width(expected=384)

        assert "384" in str(raised.value)
        assert "8" in str(raised.value)

    def test_a_matching_width_passes(self) -> None:
        FakeProvider(dimensions=384).check_width(expected=384)


class TestBatching:
    """A four-hundred-page PDF must not be held in memory as vectors."""

    def test_everything_given_comes_back_in_order(self) -> None:
        provider = FakeProvider(dimensions=4)
        texts = [f"ข้อ {n}" for n in range(23)]

        vectors = list(embed_in_batches(provider, texts, batch_size=5))

        assert len(vectors) == 23
        assert vectors == provider.embed_passages(texts)

    def test_the_model_is_called_in_bounded_batches(self) -> None:
        provider = FakeProvider(dimensions=4)

        list(embed_in_batches(provider, [f"ข้อ {n}" for n in range(23)], batch_size=5))

        assert provider.batch_sizes == [5, 5, 5, 5, 3]

    def test_nothing_in_produces_nothing_out_without_calling_the_model(self) -> None:
        provider = FakeProvider(dimensions=4)

        assert list(embed_in_batches(provider, [], batch_size=5)) == []
        assert provider.batch_sizes == []

    def test_it_yields_as_it_goes_rather_than_building_the_whole_list(self) -> None:
        """The point of batching. A generator that materialises everything
        before yielding has the memory profile it was written to avoid."""
        provider = FakeProvider(dimensions=4)
        stream = embed_in_batches(provider, [f"ข้อ {n}" for n in range(23)], batch_size=5)

        next(stream)

        assert provider.batch_sizes == [5]


class TestTheProtocol:
    def test_the_fake_satisfies_it(self) -> None:
        assert isinstance(FakeProvider(dimensions=4), EmbeddingProvider)

    def test_a_provider_reports_a_profile_naming_model_width_and_runtime(self) -> None:
        """Record 009: a `fastembed` bump changed pooling mid-work. Without the
        runtime in the string, corpora indexed either side are
        indistinguishable."""
        profile = FakeProvider(dimensions=384).profile

        assert profile.count("/") == 2
        assert "384" in profile


class TestTheRealProviderWithoutLoadingIt:
    """Construction is lazy, so most of the provider is reachable for free.

    Only `_model` and `_tokenizer` cost a download; the width table, the prefix
    pairing, and the profile string are the parts most likely to be wrong and
    they need nothing. Leaving them to the marked tests would mean CI checks
    none of it.
    """

    DEFAULT = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    QUALITY = "intfloat/multilingual-e5-large"

    def test_the_default_profile_is_the_width_the_column_was_built_for(self) -> None:
        from tamra.db.models import EMBEDDING_DIMENSIONS
        from tamra.embedding.fastembed import FastEmbedProvider

        FastEmbedProvider(model=self.DEFAULT).check_width(expected=EMBEDDING_DIMENSIONS)

    def test_the_quality_profile_does_not_fit_the_current_column(self) -> None:
        """Record 009: switching is a migration and a full re-embed, not a
        setting. It should fail at startup and say so, not at the first write."""
        from tamra.db.models import EMBEDDING_DIMENSIONS
        from tamra.embedding.fastembed import FastEmbedProvider

        with pytest.raises(DimensionMismatch, match="migration"):
            FastEmbedProvider(model=self.QUALITY).check_width(expected=EMBEDDING_DIMENSIONS)

    def test_an_e5_profile_carries_the_prefixes_it_was_trained_with(self) -> None:
        from tamra.embedding.fastembed import FastEmbedProvider

        provider = FastEmbedProvider(model=self.QUALITY)

        assert provider._query_prefix == "query: "
        assert provider._passage_prefix == "passage: "

    def test_the_default_profile_carries_none(self) -> None:
        from tamra.embedding.fastembed import FastEmbedProvider

        provider = FastEmbedProvider(model=self.DEFAULT)

        assert provider._query_prefix == ""
        assert provider._passage_prefix == ""

    def test_the_profile_string_names_model_width_and_runtime(self) -> None:
        from tamra.embedding.fastembed import FastEmbedProvider

        assert FastEmbedProvider(model=self.DEFAULT).profile.startswith(
            "paraphrase-multilingual-MiniLM-L12-v2/384/fastembed-"
        )

    def test_the_factory_returns_the_protocol_without_loading_a_model(self) -> None:
        from tamra.embedding import get_provider

        assert isinstance(get_provider(), EmbeddingProvider)


class TestTheFakeIsAWholeProvider:
    """Not a mock — a second implementation, which is the only way to find out
    whether the protocol is a protocol or a description of one class."""

    def test_it_counts_tokens(self) -> None:
        assert FakeProvider(dimensions=4).count_tokens("ข้อ 21 นักศึกษา") == 3

    def test_it_reports_an_input_limit(self) -> None:
        assert FakeProvider(dimensions=4, max_input_tokens=128).max_input_tokens == 128
