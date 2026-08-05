"""Thai-aware preprocessing — design records 005 and 006.

The failure this module exists to prevent produces no error and no results:
segment one side and not the other, and every lexical query returns nothing
while every component reports success. The test that catches that is the round
trip in ``test_lexical_round_trip.py``, which runs text through the index and
pulls it back out through a query.

What is checked here is what a round trip cannot localise — which tokens come
out, and whether the surface variants of a clause reference converge before the
composite is built.
"""

import pytest

from tamra.text import SEGMENTER_VERSION, segment, to_lexeme_source, to_search_terms


class TestNormalisation:
    """Runs on the way to lexemes only, never over the text the offsets index.

    ``normalize()`` changes character counts, so applying it to the extracted
    text would move every citation span. Record 005 makes that structurally
    impossible by keeping the normalised form in its own column; these tests
    assert only that the normalisation happens.
    """

    def test_zero_width_space_does_not_survive_into_tokens(self) -> None:
        """Some Thai documents use ZWSP as a soft word breaker.

        It is invisible, and a human typing a question never produces one, so
        honouring it on one side would tokenise the two sides differently.
        """
        assert segment("การ\u200bลงทะเบียน") == segment("การลงทะเบียน")

    def test_zero_width_non_joiner_does_not_survive_into_tokens(self) -> None:
        assert segment("การ\u200cลงทะเบียน") == segment("การลงทะเบียน")

    def test_a_non_breaking_space_separates_rather_than_joins(self) -> None:
        """NBSP is a space, not a joiner. Deleting it outright would weld the
        words on either side together — visible in Latin, silent in Thai."""
        assert segment("New\u00a0York") == segment("New York")

    def test_thai_digits_fold_to_arabic(self) -> None:
        """``normalize()`` does not do this, so it is a separate step."""
        assert "21" in segment("ข้อ ๒๑")

    def test_a_doubled_tone_mark_is_collapsed(self) -> None:
        assert segment("เก้้ด") == segment("เก้ด")


class TestSegmentation:
    def test_thai_without_spaces_becomes_several_tokens(self) -> None:
        """The premise: Postgres sees one lexeme where there are several words."""
        tokens = segment("การลงทะเบียนเรียนล่าช้า")

        assert len(tokens) > 1
        assert "ล่าช้า" in tokens

    def test_english_passes_through(self) -> None:
        assert "GPA" in segment("นักศึกษา GPA ต่ำกว่าเกณฑ์")

    def test_a_decimal_stays_one_token(self) -> None:
        assert "2.00" in segment("ระดับคะแนนเฉลี่ยสะสม 2.00")

    def test_mixed_scripts_need_no_special_case(self) -> None:
        tokens = segment("นักศึกษา GPA 2.00 ข้อ 21")

        assert {"GPA", "2.00", "21"} <= set(tokens)

    def test_lexeme_source_is_the_tokens_space_joined(self) -> None:
        assert to_lexeme_source("ข้อ 21") == " ".join(segment("ข้อ 21"))

    def test_search_terms_deduplicate_but_keep_order(self) -> None:
        assert to_search_terms("ข้อ 21 ข้อ 21") == segment("ข้อ 21")

    def test_empty_input_produces_no_tokens(self) -> None:
        assert segment("   ") == ()
        assert to_lexeme_source("") == ""


class TestClauseIdentifiers:
    """Record 004 makes these the reason the lexical half exists.

    An embedding puts ``ข้อ 21`` and ``ข้อ 22`` at effectively the same point;
    they differ by one character and govern different things. Record 006 fixes
    the composite's spelling to one Postgres keeps whole.
    """

    def test_a_clause_reference_yields_a_composite_and_its_parts(self) -> None:
        """Both, so retrieval can choose. Which one a query reaches for is a
        ranking decision that belongs to hybrid retrieval and needs eval
        numbers — but tokenisation is written at ingest, so the choice has to
        be in the index before that decision gets made."""
        tokens = segment("ข้อ 21")

        assert "ข้อ21" in tokens
        assert "ข้อ" in tokens
        assert "21" in tokens

    @pytest.mark.parametrize(
        "surface",
        ["ข้อ 21", "ข้อที่ 21", "ข้อ ๒๑", "ข้อ21", "ข้อ\u200b21", "ข้อ\u00a021"],
    )
    def test_surface_variants_converge_on_one_composite(self, surface: str) -> None:
        """A composite that did not collapse its variants would match only
        documents typed the way the question was — worse than no composite,
        because it would appear to work."""
        assert "ข้อ21" in segment(surface)

    def test_an_adjacent_clause_gets_a_different_composite(self) -> None:
        assert "ข้อ21" not in segment("ข้อ 22")

    def test_a_marker_fused_with_its_particle_is_recognised(self) -> None:
        """The tokeniser is not consistent about ``ที่``: ``ข้อที่ 21`` splits
        it out, ``ตอนที่ 3`` does not."""
        assert "ตอน3" in segment("ตอนที่ 3")

    def test_a_spelled_paragraph_ordinal_folds_to_a_number(self) -> None:
        """``วรรค`` is conventionally spelled and effectively never written
        ``วรรค 2``."""
        assert "วรรค2" in segment("ข้อ 21 วรรคสอง")

    def test_both_references_in_one_phrase_are_recognised(self) -> None:
        assert {"ข้อ21", "วรรค2"} <= set(segment("ข้อ 21 วรรคสอง"))

    def test_a_sub_clause_is_not_conflated_with_its_base(self) -> None:
        """``ข้อ 21.3`` is not ``ข้อ 21``. The composite keeps them apart; the
        parts are what still gives a broad question something to match."""
        tokens = segment("ข้อ 21.3")

        assert "ข้อ21.3" in tokens
        assert "ข้อ21" not in tokens
        assert "ข้อ" in tokens

    @pytest.mark.parametrize(
        ("phrase", "expected"),
        [
            ("หมวด 4", "หมวด4"),
            ("มาตรา 44", "มาตรา44"),
            ("ภาค 2", "ภาค2"),
            ("ลักษณะ 1", "ลักษณะ1"),
            ("อนุมาตรา 3", "อนุมาตรา3"),
        ],
    )
    def test_the_other_markers_in_the_corpus(self, phrase: str, expected: str) -> None:
        assert expected in segment(phrase)

    def test_a_marker_outside_the_list_degrades_to_its_parts(self) -> None:
        """The list is hand-written and will be incomplete — record 005 says
        so. Missing one costs the composite, not the match."""
        tokens = segment("แบบฟอร์ม 12")

        assert "แบบฟอร์ม12" not in tokens
        assert {"แบบฟอร์ม", "12"} <= set(tokens)

    def test_a_marker_with_no_number_after_it_produces_no_composite(self) -> None:
        tokens = segment("ตามข้อ บังคับ")

        assert not any(t.startswith("ข้อ") and t != "ข้อ" for t in tokens)

    def test_a_marker_at_the_very_end_of_the_text_is_left_alone(self) -> None:
        """Chunk boundaries land mid-sentence, so a marker with nothing after
        it is ordinary rather than exotic."""
        assert segment("ให้เป็นไปตามหมวด")[-1] == "หมวด"


class TestSegmenterVersion:
    def test_the_version_names_the_library_and_the_engine(self) -> None:
        """Recorded per document, so a dependency bump says what to re-ingest
        rather than only that something changed."""
        assert SEGMENTER_VERSION.startswith("pythainlp-")
        assert SEGMENTER_VERSION.endswith("/newmm")


class TestTokenisationIsPinned:
    """A PyThaiNLP upgrade can change tokenisation with no change to this
    codebase, shifting lexical results silently. Record 002 flagged it; this is
    the detector. When it goes red the decision is whether to re-ingest — not to
    edit the expectation until it passes."""

    @pytest.mark.parametrize(
        ("phrase", "expected"),
        [
            ("การลงทะเบียนเรียนล่าช้า", ("การ", "ลงทะเบียนเรียน", "ล่าช้า")),
            ("ข้อ 21 วรรคสอง", ("ข้อ21", "ข้อ", "21", "วรรค2", "วรรค", "สอง")),
        ],
    )
    def test_known_phrases_tokenise_as_recorded(
        self, phrase: str, expected: tuple[str, ...]
    ) -> None:
        assert segment(phrase) == expected
