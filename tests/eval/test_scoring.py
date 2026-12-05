"""The harness's scoring rules — record 016."""

from tamra.eval.scoring import (
    SweepPoint,
    accepted,
    choose_floor,
    clause_span,
    normalise_answer,
    sweep,
)

TEXT = "## หมวด 1\n\nข้อ 1 แรก\n\nข้อ 12 สิบสอง\n| ตาราง |\n\nข้อ ๑๓ เลขไทย\n\n## หมวด 2\n"


def test_a_clause_runs_to_the_next_heading() -> None:
    start, end = clause_span(TEXT, "ข้อ 12")  # type: ignore[misc]
    assert TEXT[start:end].startswith("ข้อ 12") and "| ตาราง |" in TEXT[start:end]
    assert "ข้อ ๑๓" not in TEXT[start:end]


def test_clause_one_does_not_match_clause_twelve_and_thai_digits_fold() -> None:
    start, end = clause_span(TEXT, "ข้อ 1")  # type: ignore[misc]
    assert TEXT[start:end].strip() == "ข้อ 1 แรก"
    start, _ = clause_span(TEXT, "ข้อ 13")  # type: ignore[misc]
    assert TEXT[start:].startswith("ข้อ ๑๓")
    assert clause_span(TEXT, "ข้อ 99") is None


def test_answers_are_compared_without_spacing_digits_or_thousands_separators() -> None:
    assert normalise_answer("ค่าปรับ ๑,๐๐๐ บาท") == "ค่าปรับ1000บาท"
    assert accepted("ต้องลงทะเบียน 9 หน่วยกิต [1]", ["9หน่วยกิต"])
    assert not accepted("ต้องลงทะเบียน 12 หน่วยกิต", ["9หน่วยกิต"])


def test_the_sweep_counts_none_as_blocked() -> None:
    [point] = sweep([0.9, 0.4, None], [0.2, 0.8], [0.5])
    assert (point.answerable_pass, point.must_abstain_block) == (1 / 3, 1 / 2)


def test_the_floor_rule_maximises_balance_and_breaks_ties_low() -> None:
    points = [SweepPoint(0.4, 1.0, 0.5), SweepPoint(0.5, 0.9, 0.6), SweepPoint(0.6, 0.5, 0.9)]
    assert choose_floor(points).floor == 0.4
