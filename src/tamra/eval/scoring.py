"""Deterministic scoring — record 016. No model judges another."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pythainlp.util import thai_digit_to_arabic_digit

_HEADING = re.compile(r"(?m)^(?:ข้อ\s*\d+|#)")


def fold(text: str) -> str:
    """Thai digits to Arabic. One code point for one, so offsets survive."""
    folded: str = thai_digit_to_arabic_digit(text)
    return folded


def clause_span(text: str, clause: str) -> tuple[int, int] | None:
    """Locate ``ข้อ N`` by its heading line; it runs to the next heading."""
    number = fold(clause).split()[-1]
    folded = fold(text)
    match = re.search(rf"(?m)^ข้อ\s*{re.escape(number)}(?!\d)", folded)
    if match is None:
        return None
    following = _HEADING.search(folded, match.end())
    return match.start(), following.start() if following else len(folded)


def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def normalise_answer(text: str) -> str:
    text = fold(text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return re.sub(r"\s+", "", text)


def accepted(answer: str, accept: Iterable[str]) -> bool:
    body = normalise_answer(answer)
    return any(normalise_answer(option) in body for option in accept)


@dataclass(frozen=True)
class SweepPoint:
    floor: float
    answerable_pass: float
    must_abstain_block: float

    @property
    def balanced(self) -> float:
        return (self.answerable_pass + self.must_abstain_block) / 2


def sweep(
    answerable: Sequence[float | None],
    must_abstain: Sequence[float | None],
    floors: Sequence[float],
) -> list[SweepPoint]:
    """Gate 1's pass and block rates at each floor, from each question's best cosine."""

    def rate(scores: Sequence[float | None], floor: float, passing: bool) -> float:
        hits = sum(1 for s in scores if (s is not None and s >= floor) == passing)
        return hits / len(scores) if scores else 0.0

    return [
        SweepPoint(round(f, 4), rate(answerable, f, True), rate(must_abstain, f, False))
        for f in floors
    ]


def choose_floor(points: Sequence[SweepPoint]) -> SweepPoint:
    """Maximise balanced accuracy; ties go to the lower floor, since Gate 2 sits
    behind a floor that lets too much through and nothing sits behind one that
    blocks too much (record 016)."""
    return max(points, key=lambda p: (round(p.balanced, 6), -p.floor))


__all__ = [
    "SweepPoint",
    "accepted",
    "choose_floor",
    "clause_span",
    "fold",
    "normalise_answer",
    "overlaps",
    "sweep",
]
