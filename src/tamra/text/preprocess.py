"""Thai-aware preprocessing, shared by ingest and query — design records 005/006.

One entry point, two renderings. Ingest stores :func:`to_lexeme_source` in
``chunks.lexeme_source``; query passes the same text through
:func:`to_search_terms`. Both derive from :func:`segment`, so the failure record
003 named — segmenting one side and not the other, which returns nothing and
raises nothing — is an import that does not exist rather than a discipline to
maintain.

The module lives here rather than under ``ingest/`` or ``retrieval/`` because
putting it in either would make the other import across a package boundary, and
the cheap fix the first time query-side behaviour needed adjusting would be a
local variant.

**Normalisation never touches the text that character offsets index.**
``normalize()`` changes character counts, so running it over the extracted text
would move every citation span a few characters — wrong in the way hardest to
notice, because the highlighted span still looks about right. Everything here
runs on the way to lexemes, and ``lexeme_source`` is a separate column so that
stays structurally true.
"""

import re
import unicodedata
from collections.abc import Sequence

import pythainlp
from pythainlp.tokenize import word_tokenize
from pythainlp.util import normalize as _normalise_thai
from pythainlp.util import thai_digit_to_arabic_digit

_ENGINE = "newmm"

#: Recorded on every document. A constant says which version is current; the
#: column on ``documents`` says which rows were built under which, and that is
#: the question a dependency bump actually raises.
SEGMENTER_VERSION = f"pythainlp-{pythainlp.__version__}/{_ENGINE}"

# Zero-width characters are deleted: a document may use ZWSP as a soft word
# breaker, but a human typing a question never produces one, so honouring it on
# one side would tokenise the two sides differently. NBSP becomes an ordinary
# space instead of being deleted — it is a separator, and removing it would weld
# the words on either side together.
_SEPARATORS = str.maketrans(
    {
        "\u200b": None,  # zero-width space
        "\u200c": None,  # zero-width non-joiner
        "\u200d": None,  # zero-width joiner
        "\ufeff": None,  # byte-order mark
        "\u00a0": " ",  # no-break space: a separator, not a joiner
    }
)

# Markers a Thai regulation numbers its structure with. Hand-written, and it
# will be incomplete — a marker not listed costs the composite, not the match,
# because the parts are emitted either way.
_MARKERS = frozenset({"ข้อ", "หมวด", "มาตรา", "ภาค", "ตอน", "ลักษณะ", "วรรค", "อนุมาตรา"})

_PARTICLE = "ที่"

# `วรรค` is conventionally spelled and effectively never written `วรรค 2`.
# Bounded at ten because clause paragraphs do not go deeper.
_SPELLED_ORDINALS = {
    "หนึ่ง": "1",
    "สอง": "2",
    "สาม": "3",
    "สี่": "4",
    "ห้า": "5",
    "หก": "6",
    "เจ็ด": "7",
    "แปด": "8",
    "เก้า": "9",
    "สิบ": "10",
}

_NUMBER = re.compile(r"^\d+(?:\.\d+)*$")


def normalise(text: str) -> str:
    """Fold the variants that must not produce different tokens.

    Order matters: separators go before ``normalize()`` so it sees whole words,
    and Thai digits fold afterwards because ``normalize()`` does not touch them.
    """
    text = unicodedata.normalize("NFC", text)
    text = text.translate(_SEPARATORS)
    text = _normalise_thai(text)
    folded: str = thai_digit_to_arabic_digit(text)
    return folded


def segment(text: str) -> tuple[str, ...]:
    """Tokenise, and expand clause references into a composite plus its parts."""
    tokens = [
        t
        for t in word_tokenize(normalise(text), engine=_ENGINE, keep_whitespace=False)
        if t.strip()
    ]
    return tuple(_with_clause_composites(tokens))


def to_lexeme_source(text: str) -> str:
    """The ingest rendering: what goes in ``chunks.lexeme_source``."""
    return " ".join(segment(text))


def to_search_terms(text: str) -> tuple[str, ...]:
    """The query rendering: terms to build a ``tsquery`` from.

    Deduplicated with order preserved. How they are combined — conjunction,
    disjunction, or weighted — is a ranking decision for hybrid retrieval to
    make against evaluation numbers, not one to fix here.
    """
    return tuple(dict.fromkeys(segment(text)))


def _with_clause_composites(tokens: Sequence[str]) -> list[str]:
    """Insert ``ข้อ21`` immediately before the ``ข้อ 21`` it was read from.

    Both, never one: the composite is what keeps clause 21 from matching clause
    22, and the parts are what still gives a broadly phrased question something
    to match. Which of them a query uses is retrieval's choice, and it can only
    be made later if the index carries both — record 005.
    """
    out: list[str] = []
    index = 0
    while index < len(tokens):
        marker, after_marker = _read_marker(tokens, index)
        number = _read_number(tokens, after_marker) if marker is not None else None

        if marker is None or number is None:
            out.append(tokens[index])
            index += 1
            continue

        # Concatenated, not joined by punctuation: the `simple` parser splits
        # on `_`, `-`, `.` and `:`, so a punctuated composite decomposes into
        # the lexemes the parts already contribute and is never matchable —
        # record 006.
        out.append(f"{marker}{number}")
        # The marker without its particle, and the number as written. Emitting
        # the reference's surface form instead would leave `ข้อที่ 21` and
        # `ข้อ 21` differing by a stray `ที่`, so the two would converge on one
        # composite and still fail to match each other under a conjunctive
        # query — variants have to converge in the parts too, not only in the
        # token built from them.
        out.append(marker)
        out.append(tokens[after_marker])
        index = after_marker + 1
    return out


def _read_marker(tokens: Sequence[str], index: int) -> tuple[str | None, int]:
    """Return the marker at ``index`` and where its number would start.

    The tokeniser is not consistent about the particle: ``ข้อที่ 21`` splits it
    into its own token while ``ตอนที่ 3`` fuses it onto the marker, so both
    shapes are matched.
    """
    token = tokens[index]

    if token in _MARKERS:
        after = index + 1
        if after < len(tokens) and tokens[after] == _PARTICLE:
            after += 1
        return token, after

    fused = token.removesuffix(_PARTICLE)
    if fused != token and fused in _MARKERS:
        return fused, index + 1

    return None, index


def _read_number(tokens: Sequence[str], index: int) -> str | None:
    """Read a clause number in any of the forms the corpus writes one.

    Thai digits have already folded to Arabic in :func:`normalise`, so only two
    shapes remain: a numeral, possibly dotted for a sub-clause, or a spelled
    ordinal.
    """
    if index >= len(tokens):
        return None

    token = tokens[index]
    if _NUMBER.match(token):
        return token
    return _SPELLED_ORDINALS.get(token)


__all__ = [
    "SEGMENTER_VERSION",
    "normalise",
    "segment",
    "to_lexeme_source",
    "to_search_terms",
]
