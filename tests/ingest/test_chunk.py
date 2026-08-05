"""Parent/child chunking — design record 008.

:class:`TestTheOffsetsContract` is the file. Everything else is a preference
about where boundaries fall; that class is the property a citation is. A chunker
that trims after computing an offset, or that rebuilds text by rejoining lines
it split, produces highlights that land a few characters off — and a highlight
that is nearly right looks exactly as trustworthy as one that is right.

Token budgets here are counted in whitespace words unless a test says otherwise,
because what is under test is where boundaries fall rather than which tokenizer
counts them. Record 008 makes the real counter the embedding model's, injected.
"""

from itertools import pairwise

import pytest

from tamra.ingest.chunk import Chunked, chunk

REGULATION = """หมวด 1 บททั่วไป

ข้อ 1 ข้อบังคับนี้เรียกว่า ข้อบังคับว่าด้วยการศึกษาระดับปริญญาตรี

ข้อ 2 ให้ใช้ข้อบังคับนี้ตั้งแต่ปีการศึกษา 2569 เป็นต้นไป

หมวด 2 การลงทะเบียนเรียน

ข้อ 21 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิตต่อภาคการศึกษาปกติ

ข้อ 22 การเพิ่มและถอนรายวิชาให้เป็นไปตามปฏิทินการศึกษา
"""


def words(text: str) -> int:
    return len(text.split())


def chunked(text: str, **kwargs: object) -> Chunked:
    defaults: dict[str, object] = {"count_tokens": words, "parent_tokens": 40, "child_tokens": 12}
    return chunk(text, **{**defaults, **kwargs})  # type: ignore[arg-type]


class TestTheOffsetsContract:
    """Record 008 states this before anything else, so it is tested first.

    Chunks are produced as spans into the artifact and their text is sliced
    from those spans at the end. These assertions are what makes that
    structural rather than a thing to remember.
    """

    @pytest.mark.parametrize(
        "text",
        [
            REGULATION,
            "ข้อ 21 สั้น",
            "no headings at all, just a single run of ordinary prose text here",
            "หมวด 1\n\nข้อ 1 ก\n\nข้อ 2 ข\n",
            "  leading spaces survive\nand trailing ones do not   ",
        ],
    )
    def test_slicing_the_source_reproduces_every_chunk_exactly(self, text: str) -> None:
        result = chunked(text)

        for piece in result.all():
            assert text[piece.char_start : piece.char_end] == piece.text

    def test_a_child_span_lies_inside_its_parent(self) -> None:
        result = chunked(REGULATION)

        parents = {parent.ordinal: parent for parent in result.parents}
        for child in result.children:
            parent = parents[child.parent_ordinal]
            assert parent.char_start <= child.char_start
            assert child.char_end <= parent.char_end

    def test_parents_tile_the_document_in_order(self) -> None:
        """Text belonging to no parent is text no citation can reach."""
        result = chunked(REGULATION)

        assert result.parents[0].char_start == 0
        for current, following in pairwise(result.parents):
            assert current.char_end <= following.char_start

    def test_children_of_one_parent_do_not_overlap(self) -> None:
        result = chunked(REGULATION)

        for parent in result.parents:
            spans = [
                (child.char_start, child.char_end)
                for child in result.children
                if child.parent_ordinal == parent.ordinal
            ]
            for (_, end), (next_start, _) in pairwise(spans):
                assert end <= next_start

    def test_no_chunk_is_empty(self) -> None:
        """An empty span would embed to a vector of nothing and retrieve for
        anything."""
        for piece in chunked(REGULATION).all():
            assert piece.text.strip()
            assert piece.char_end > piece.char_start


class TestStructure:
    def test_a_heading_never_ends_a_chunk(self) -> None:
        """A chunk ending in `ข้อ 22` and nothing else retrieves on ข้อ 22 and
        then answers with the text of clause 21 — record 004's failure."""
        for piece in chunked(REGULATION).all():
            last = piece.text.rstrip().rsplit("\n", 1)[-1].strip()
            assert not _is_bare_heading(last), f"chunk ends on a bare heading: {piece.text!r}"

    def test_a_clause_stays_with_its_heading(self) -> None:
        result = chunked(REGULATION, child_tokens=8)

        holding = [c for c in result.children if "ข้อ 21" in c.text]
        assert holding, "the clause heading vanished"
        assert any("เก้าหน่วยกิต" in c.text for c in holding)

    def test_markdown_headings_split_too(self) -> None:
        text = "# One\n\nalpha beta\n\n# Two\n\ngamma delta\n"

        result = chunked(text, parent_tokens=6, child_tokens=6)

        assert len(result.parents) >= 2

    def test_a_heading_with_no_blank_line_before_it_still_splits(self) -> None:
        """A regulation that runs one clause straight on from the previous is
        ordinary; treating the pair as one block puts a boundary nowhere
        useful."""
        text = "ข้อ 21 นักศึกษาต้องลงทะเบียน\nข้อ 22 การเพิ่มและถอนรายวิชา\n"

        result = chunked(text, parent_tokens=100, child_tokens=100)

        assert len(result.parents) == 2

    def test_a_mid_sentence_clause_reference_is_not_a_heading(self) -> None:
        """`วรรค` and `อนุมาตรา` appear inside sentences — record 008 keeps them
        out of the heading set for exactly this reason."""
        text = "ข้อ 21 ให้เป็นไปตามความในวรรคสอง และอนุมาตรา 3 ของข้อนี้ ซึ่งกำหนดไว้"

        result = chunked(text, parent_tokens=100, child_tokens=100)

        assert len(result.parents) == 1


class TestTables:
    """Parents must not split a table; children may.

    Record 002 wanted large parents precisely so a rate table reaches the model
    whole. Children exist to retrieve, and parent expansion puts the table back
    together before anything is generated from it.
    """

    MARKDOWN = (
        "ข้อ 30 อัตราค่าธรรมเนียม\n\n"
        "| รายการ | อัตรา |\n| --- | --- |\n| ลงทะเบียนล่าช้า | 200 |\n"
        "| ขอจบการศึกษา | 500 |\n| ใบรับรอง | 100 |\n"
    )

    # Three columns: record 008 requires two runs of two or more spaces, which
    # is what a flattened column layout looks like and ordinary prose does not.
    COLUMNS = (
        "ข้อ 30 อัตรา\n\n"
        "รายการ      อัตรา      หมายเหตุ\n"
        "ลงทะเบียน      200      ต่อภาค\n"
        "ใบรับรอง      100      ต่อฉบับ\n"
    )

    def test_a_markdown_table_survives_in_a_parent(self) -> None:
        result = chunked(self.MARKDOWN, parent_tokens=100, child_tokens=4)

        holding = [p for p in result.parents if "| ลงทะเบียนล่าช้า" in p.text]
        assert holding, "the table vanished"
        assert all("| ใบรับรอง | 100 |" in p.text for p in holding), "the table was split"

    def test_a_column_layout_flattened_from_a_pdf_survives_in_a_parent(self) -> None:
        """Record 007 keeps internal whitespace precisely so this signal
        survives extraction."""
        result = chunked(self.COLUMNS, parent_tokens=100, child_tokens=3)

        holding = [p for p in result.parents if "ลงทะเบียน      200" in p.text]
        assert holding
        assert all("ใบรับรอง      100" in p.text for p in holding)

    def test_ordinary_prose_is_not_mistaken_for_a_table(self) -> None:
        """One double space is a typo, not a column."""
        text = "ข้อ 21 นักศึกษา  ต้องลงทะเบียน\nไม่น้อยกว่า  เก้าหน่วยกิต\n"

        result = chunked(text, parent_tokens=4, child_tokens=2)

        assert len(result.parents) > 1


class TestBudgets:
    def test_children_are_smaller_than_parents(self) -> None:
        result = chunked(REGULATION)

        assert max(c.token_count for c in result.children) <= max(
            p.token_count for p in result.parents
        )

    def test_token_counts_are_recorded_with_the_supplied_counter(self) -> None:
        """Record 008: the number is denominated in the embedding model's
        tokens, and the chunker takes the counter rather than importing one."""
        result = chunk(REGULATION, count_tokens=lambda text: 7, parent_tokens=40, child_tokens=12)

        assert {piece.token_count for piece in result.all()} == {7}

    def test_a_paragraph_larger_than_the_budget_is_split_at_lines(self) -> None:
        text = "ข้อ 21 " + "\n".join(f"บรรทัด {n} ของข้อนี้" for n in range(40))

        result = chunked(text, parent_tokens=20, child_tokens=6)

        assert len(result.children) > 1
        for child in result.children:
            assert text[child.char_start : child.char_end] == child.text

    def test_a_single_line_larger_than_the_budget_is_cut(self) -> None:
        """The last rung of record 008's ladder. A chunk that cannot be
        embedded is worse than one cut at an awkward place."""
        text = "ข้อ 21 " + " ".join(f"คำที่{n}" for n in range(200))

        result = chunked(text, parent_tokens=30, child_tokens=10)

        assert all(c.token_count <= 10 for c in result.children)
        for child in result.children:
            assert text[child.char_start : child.char_end] == child.text


class TestDegenerateInput:
    def test_empty_text_produces_nothing(self) -> None:
        assert chunked("").all() == []

    def test_whitespace_only_produces_nothing(self) -> None:
        assert chunked("   \n\n  \n").all() == []

    def test_a_document_smaller_than_one_child_is_one_of_each(self) -> None:
        result = chunked("ข้อ 21 สั้นมาก")

        assert len(result.parents) == 1
        assert len(result.children) == 1
        assert result.children[0].parent_ordinal == result.parents[0].ordinal


def _is_bare_heading(line: str) -> bool:
    if line.startswith("#"):
        return len(line.lstrip("#").split()) <= 2
    parts = line.split()
    return (
        len(parts) == 2
        and parts[0] in {"หมวด", "ข้อ", "มาตรา", "ภาค", "ตอน", "ลักษณะ"}
        and parts[1].rstrip(".").isdigit()
    )
