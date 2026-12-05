"""Gate 2 and the streaming hold-back — record 013."""

import pytest

from tamra.generation.grounding import CitationStream, clean_markers


def _run(pieces: list[str], count: int = 3) -> tuple[CitationStream, list[tuple[str, object]]]:
    stream = CitationStream(count)
    out: list[tuple[str, object]] = []
    for piece in pieces:
        out += [(e.kind, e.text or e.marker) for e in stream.feed(piece)]
    out += [(e.kind, e.text or e.marker) for e in stream.finish()]
    return stream, out


@pytest.mark.parametrize(
    ("text", "cleaned", "markers"),
    [
        ("a [1] b [2]", "a [1] b [2]", [1, 2]),
        ("a [1, 2]", "a [1][2]", [1, 2]),
        ("a [4]", "a ", []),
        ("a [0][3]", "a [3]", [3]),
        ("a [2，9]", "a [2]", [2]),
        ("no markers", "no markers", []),
        ("[x] is not a marker", "[x] is not a marker", []),
    ],
)
def test_markers_outside_the_evidence_are_dropped(
    text: str, cleaned: str, markers: list[int]
) -> None:
    assert clean_markers(text, 3) == (cleaned, markers)


def test_nothing_is_released_before_the_first_valid_marker() -> None:
    stream = CitationStream(2)
    assert stream.feed("ตอบว่า ") == []
    assert stream.feed("9 หน่วยกิต ") == []
    events = stream.feed("[1] ต่อ")
    assert [(e.kind, e.text or e.marker) for e in events] == [
        ("text", "ตอบว่า 9 หน่วยกิต [1] ต่อ"),
        ("citation", 1),
    ]


def test_a_marker_split_across_pieces_is_held_until_complete() -> None:
    stream, events = _run(["ได้ [1] และ [", "2", "] จบ"])
    assert stream.text == "ได้ [1] และ [2] จบ"
    assert ("citation", 2) in events


def test_an_invalid_marker_split_across_pieces_never_reaches_the_reader() -> None:
    stream, events = _run(["ได้ [1] และ [", "9] จบ"])
    assert "[9" not in "".join(str(text) for kind, text in events if kind == "text")
    assert stream.markers == [1]


def test_an_answer_that_never_cites_is_never_released() -> None:
    stream, events = _run(["ตอบ ", "จากความรู้ ", "[7]"])
    assert events == [] and not stream.released


def test_a_refusal_that_cites_is_still_a_refusal() -> None:
    stream, events = _run(["NO_ANSWER [1]"])
    assert events == [] and not stream.released and stream.declined


def test_an_unclosed_bracket_at_the_end_is_released_as_text() -> None:
    stream, _ = _run(["ได้ [1] ดู [ตาราง"])
    assert stream.text.endswith("[ตาราง")
