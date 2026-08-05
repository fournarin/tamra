"""Parsing an uploaded file into the text artifact — design record 007.

The artifact is the coordinate system every citation is expressed in. A chunk's
``char_start``/``char_end`` are indices into :attr:`ParsedDocument.text`, and a
citation resolves by fetching this artifact and slicing it, so anything that
changes how the text is produced invalidates every offset already stored. That
is what ``PARSER_VERSION`` is for, and why it is written inside the artifact
rather than only onto the document row.

Failures here are classified rather than counted (record 002). Everything this
module raises is permanent: an encrypted file, a truncated one, and a scan with
no text layer do not become readable on the third attempt, and retrying them
converts a two-second error message into a ninety-second one.
"""

import io
import json
import unicodedata
from dataclasses import dataclass
from typing import Any, Self

import pdfplumber
import pypdf
from pypdf.errors import PdfReadError

PDF_MIME = "application/pdf"
TEXT_MIMES = frozenset({"text/plain", "text/markdown", "text/x-markdown"})

#: Both libraries, unconditionally: either may have produced any given page, so
#: the string has to be enough on its own to decide whether a stored offset is
#: still valid.
PARSER_VERSION = f"pypdf-{pypdf.__version__}+pdfplumber-{pdfplumber.__version__}"


class ParseError(Exception):
    """Base for every parse failure. All of them are permanent."""


class UnsupportedType(ParseError):
    """Nothing here can read that media type."""


class EncryptedDocument(ParseError):
    """The file is encrypted and no password is on offer."""


class UnreadableDocument(ParseError):
    """Truncated, corrupt, or not the type it claims to be."""


class NoExtractableText(ParseError):
    """Parsed, but no page carries text.

    Record 007 rules out OCR, so this is the end of the road rather than a
    prompt to try harder.
    """


@dataclass(frozen=True)
class ParsedDocument:
    """The text artifact, in memory.

    ``pages[i]`` is the half-open ``[start, end)`` range of page *i+1* within
    ``text``. The ranges tile the text: anything between two of them would be
    text a citation could land in that no page number describes.
    """

    text: str
    pages: list[tuple[int, int]]

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def page_text(self, index: int) -> str:
        start, end = self.pages[index]
        return self.text[start:end]

    def to_artifact(self) -> str:
        """Serialise for object storage.

        ``ensure_ascii`` is off because the corpus is Thai and escaping it
        would triple the artifact for no benefit; the separators are pinned
        because storage is content-addressed and a parser whose output varied
        would store a new object on every re-ingest of the same file.
        """
        return json.dumps(
            {
                "parser_version": PARSER_VERSION,
                "text": self.text,
                "pages": [list(span) for span in self.pages],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @classmethod
    def from_artifact(cls, artifact: dict[str, Any]) -> Self:
        return cls(
            text=artifact["text"],
            pages=[(int(start), int(end)) for start, end in artifact["pages"]],
        )


def parse(data: bytes, *, mime: str) -> ParsedDocument:
    """Extract text and page offsets from an uploaded file."""
    if mime == PDF_MIME:
        pages = _pdf_pages(data)
    elif mime in TEXT_MIMES:
        pages = [_decode(data)]
    else:
        raise UnsupportedType(mime)

    normalised = [_normalise(page) for page in pages]
    if not any(page.strip() for page in normalised):
        raise NoExtractableText(
            "no text could be extracted from any page; "
            "a scanned document without a text layer cannot be indexed"
        )

    return ParsedDocument(text="\n".join(normalised), pages=_spans(normalised))


def _spans(pages: list[str]) -> list[tuple[int, int]]:
    """Offsets of each page within the joined text.

    Built from the same list that is joined, rather than by searching for each
    page in the result — a page whose text appears twice would otherwise be
    located at the first occurrence and every offset after it would be wrong.
    """
    spans: list[tuple[int, int]] = []
    cursor = 0
    for page in pages:
        spans.append((cursor, cursor + len(page)))
        cursor += len(page) + 1  # the newline that joins this page to the next
    return spans


def _normalise(text: str) -> str:
    """Record 007's four steps, and nothing more.

    De-hyphenation and whitespace collapsing both read better and highlight
    worse: a span computed against collapsed whitespace does not line up with
    the document the reader is looking at, and the citation is the product.

    This runs once. Nothing downstream may alter the text — segmentation
    normalises on its own path to ``lexeme_source`` and never writes back
    (record 005).
    """
    text = text.lstrip("﻿")
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    # Trailing line breaks go too, or the single newline record 007 joins pages
    # with would not be single: `extract_text()` ends a page with one, so
    # concatenating two pages verbatim puts a blank line between them and the
    # break a reader sees stops matching the break the offsets describe.
    # Leading whitespace stays — that is where the text starts on the page.
    return text.rstrip("\n")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnreadableDocument(f"not valid UTF-8: {exc.reason}") from exc


def _pdf_pages(data: bytes) -> list[str]:
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
    except (PdfReadError, OSError, ValueError) as exc:
        raise UnreadableDocument(f"could not be opened as a PDF: {exc}") from exc

    if reader.is_encrypted:
        raise EncryptedDocument(
            "the file is encrypted; decrypt it before uploading, "
            "as no password can be supplied here"
        )

    try:
        pages = [page.extract_text() or "" for page in reader.pages]
    except PdfReadError as exc:
        raise UnreadableDocument(f"the PDF could not be read: {exc}") from exc

    if not any(page.strip() for page in pages):
        # Nothing to rescue page by page, and opening it a second time with the
        # slower library would only reach the same answer.
        return pages

    return _rescue_empty_pages(data, pages)


def _rescue_empty_pages(data: bytes, pages: list[str]) -> list[str]:
    """Re-extract, with pdfplumber, only the pages pypdf found nothing on.

    A per-page trigger rather than a judgement about whether a document is
    "layout-heavy": that would need a threshold nobody can defend, and would
    make extraction depend on a tuning constant. pdfplumber is the slower and
    more capable of the two, so it is worth its cost exactly where the cheap
    one returned nothing.
    """
    empty = [index for index, page in enumerate(pages) if not page.strip()]
    if not empty:
        return pages

    rescued = list(pages)
    try:
        with pdfplumber.open(io.BytesIO(data)) as document:
            for index in empty:
                rescued[index] = document.pages[index].extract_text() or ""
    except Exception:
        # The cheap extraction already produced text for most of the document.
        # Losing the pages it could not read is a worse outcome than losing the
        # whole upload, so a fallback that fails leaves the first result alone.
        return pages

    return rescued


__all__ = [
    "PARSER_VERSION",
    "EncryptedDocument",
    "NoExtractableText",
    "ParseError",
    "ParsedDocument",
    "UnreadableDocument",
    "UnsupportedType",
    "parse",
]
