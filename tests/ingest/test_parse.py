"""Parsing to the text artifact — design record 007.

The property everything else rests on is in :class:`TestOffsetsAreTrue`: the
page ranges have to slice the text back to the page they describe. Every
citation in the product is an offset into this artifact, so a parser that is
merely *close* produces highlights that are merely close, which is worse than
none — a user who is shown the wrong sentence has been told something false
with a source attached.
"""

import json
from collections.abc import Callable, Sequence
from typing import ClassVar

import pdfplumber
import pytest
from pypdf.errors import PdfReadError

from tamra.ingest.parse import (
    PARSER_VERSION,
    EncryptedDocument,
    NoExtractableText,
    ParsedDocument,
    UnreadableDocument,
    UnsupportedType,
    parse,
)

# Declared here rather than imported from conftest: `tests` is not a
# package, so a fixture's type has to be spelled where it is used.
PdfBuilder = Callable[[Sequence[str]], bytes]

THAI = "ข้อ 21 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิต\n"


class TestPlainTextAndMarkdown:
    def test_utf8_text_round_trips(self) -> None:
        parsed = parse(THAI.encode(), mime="text/plain")

        assert parsed.text == THAI.rstrip("\n")
        assert parsed.page_count == 1

    def test_markdown_keeps_its_markup(self) -> None:
        """Structure is chunking's input — record 002 splits on headings, so a
        parser that stripped them would be discarding the signal."""
        parsed = parse(b"# %s\n\ntext" % b"Heading", mime="text/markdown")

        assert "# Heading" in parsed.text

    def test_windows_line_endings_normalise(self) -> None:
        parsed = parse(b"one\r\ntwo\r\n", mime="text/plain")

        assert "\r" not in parsed.text
        assert parsed.text == "one\ntwo"

    def test_a_byte_order_mark_is_dropped(self) -> None:
        """It would otherwise occupy offset 0 and shift every span by one."""
        parsed = parse("﻿ข้อ 21".encode(), mime="text/plain")

        assert parsed.text.startswith("ข้อ")

    def test_trailing_whitespace_is_stripped_per_line(self) -> None:
        parsed = parse(b"one   \ntwo\t\n", mime="text/plain")

        assert parsed.text == "one\ntwo"

    def test_undecodable_bytes_are_a_permanent_failure(self) -> None:
        with pytest.raises(UnreadableDocument):
            parse(b"\xff\xfe\x00\x00 not utf-8", mime="text/plain")

    def test_an_unsupported_type_says_so(self) -> None:
        with pytest.raises(UnsupportedType):
            parse(b"...", mime="application/vnd.ms-excel")


class TestPdf:
    def test_each_page_becomes_text(self, make_pdf: PdfBuilder) -> None:
        parsed = parse(make_pdf(["first page", "second page"]), mime="application/pdf")

        assert parsed.page_count == 2
        assert "first page" in parsed.text
        assert "second page" in parsed.text

    def test_pages_are_joined_with_one_newline(self, make_pdf: PdfBuilder) -> None:
        """Record 007. Joining with nothing would weld the last word of a page
        to the first of the next into a token that exists in no dictionary."""
        parsed = parse(make_pdf(["alpha", "beta"]), mime="application/pdf")

        assert "alpha\nbeta" in parsed.text

    def test_a_blank_page_is_not_a_failure(self, make_pdf: PdfBuilder) -> None:
        """A regulation with a blank verso is ordinary."""
        parsed = parse(make_pdf(["only page one", ""]), mime="application/pdf")

        assert parsed.page_count == 2

    def test_a_document_with_no_text_anywhere_is_permanent(self, blank_pdf: bytes) -> None:
        """Record 007 rules out OCR, so this cannot be rescued and must not be
        retried — retrying converts a two-second error into a ninety-second one
        and buries the cause under identical stack traces."""
        with pytest.raises(NoExtractableText):
            parse(blank_pdf, mime="application/pdf")

    def test_an_encrypted_document_names_the_reason(self, encrypted_pdf: bytes) -> None:
        with pytest.raises(EncryptedDocument):
            parse(encrypted_pdf, mime="application/pdf")

    def test_something_that_is_not_a_pdf_is_permanent(self) -> None:
        with pytest.raises(UnreadableDocument):
            parse(b"not a pdf at all", mime="application/pdf")

    def test_a_file_that_opens_and_then_fails_is_permanent(
        self, make_pdf: PdfBuilder, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A PDF whose header is fine and whose body is truncated.

        The whole document fails rather than yielding the pages that did read:
        a partially extracted document indexes with holes that nothing
        downstream can see, and answers drawn from it are confidently missing
        their evidence.
        """

        class FailingPage:
            def extract_text(self) -> str:
                raise PdfReadError("stream ended unexpectedly")

        class FailingReader:
            is_encrypted = False
            pages: ClassVar[list[FailingPage]] = [FailingPage()]

            def __init__(self, *args: object, **kwargs: object) -> None: ...

        monkeypatch.setattr("tamra.ingest.parse.pypdf.PdfReader", FailingReader)

        with pytest.raises(UnreadableDocument):
            parse(make_pdf(["page"]), mime="application/pdf")


class TestTheFallbackDegradesRatherThanFails:
    def test_pages_pypdf_cannot_read_are_retried_with_pdfplumber(
        self, make_pdf: PdfBuilder, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The trigger is per page and deterministic — record 007."""
        seen: list[int] = []
        original = pdfplumber.open

        def watched(source: object, *args: object, **kwargs: object) -> object:
            seen.append(1)
            return original(source, *args, **kwargs)

        monkeypatch.setattr("tamra.ingest.parse.pdfplumber.open", watched)
        parse(make_pdf(["has text", ""]), mime="application/pdf")

        assert seen, "a page pypdf found nothing on was not retried"

    def test_a_fallback_that_itself_fails_keeps_what_was_already_read(
        self, make_pdf: PdfBuilder, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Losing the pages the cheap extractor could not read beats losing the
        upload: the rest of the document is still worth indexing, and the
        missing pages are visible as empty rather than as an error nobody can
        act on."""

        def explode(*args: object, **kwargs: object) -> object:
            raise RuntimeError("pdfplumber fell over")

        monkeypatch.setattr("tamra.ingest.parse.pdfplumber.open", explode)

        parsed = parse(make_pdf(["has text", ""]), mime="application/pdf")

        assert "has text" in parsed.text
        assert parsed.page_count == 2


class TestOffsetsAreTrue:
    """The property the whole design rests on.

    If a page range does not slice back to its own page, every citation drawn
    from that page points somewhere else — and nothing fails, because the
    highlight still lands on plausible text.
    """

    def test_every_page_range_slices_back_to_that_page(self, make_pdf: PdfBuilder) -> None:
        parsed = parse(make_pdf(["alpha one", "beta two", "gamma three"]), mime="application/pdf")

        for index, (start, end) in enumerate(parsed.pages):
            assert parsed.text[start:end] == parsed.page_text(index)

    def test_the_ranges_tile_the_text_without_gaps_or_overlap(self, make_pdf: PdfBuilder) -> None:
        """Anything between two pages that belongs to neither is text a
        citation could land in and no page number could describe."""
        parsed = parse(make_pdf(["alpha", "beta", "gamma"]), mime="application/pdf")

        assert parsed.pages[0][0] == 0
        for (_, end), (next_start, _) in zip(parsed.pages, parsed.pages[1:], strict=False):
            # One character apart: the newline that joins them.
            assert next_start == end + 1
        assert parsed.pages[-1][1] == len(parsed.text)

    def test_a_single_page_document_covers_all_of_its_text(self) -> None:
        parsed = parse(THAI.encode(), mime="text/plain")

        assert parsed.pages == [(0, len(parsed.text))]

    def test_offsets_survive_the_json_the_artifact_is_stored_as(self, make_pdf: PdfBuilder) -> None:
        """The artifact is written and read back much later, so the offsets
        have to mean the same thing on the far side of serialisation."""
        parsed = parse(make_pdf(["alpha one", "beta two"]), mime="application/pdf")

        restored = ParsedDocument.from_artifact(json.loads(parsed.to_artifact()))

        assert restored.text == parsed.text
        assert restored.pages == parsed.pages
        for index, (start, end) in enumerate(restored.pages):
            assert restored.text[start:end] == parsed.page_text(index)


class TestTheArtifact:
    def test_it_carries_the_parser_that_produced_the_offsets(self, make_pdf: PdfBuilder) -> None:
        """Record 007: a resolver can check the artifact it fetched was made by
        the parser the offsets assume, rather than trusting two rows were
        written together."""
        artifact = json.loads(parse(make_pdf(["page"]), mime="application/pdf").to_artifact())

        assert artifact["parser_version"] == PARSER_VERSION
        assert set(artifact) == {"parser_version", "text", "pages"}

    def test_the_version_names_both_libraries(self) -> None:
        """Either may have produced any given page, so the string has to be
        enough to decide whether a stored offset is still valid."""
        assert "pypdf-" in PARSER_VERSION
        assert "pdfplumber-" in PARSER_VERSION

    def test_the_artifact_is_deterministic_for_the_same_bytes(self, make_pdf: PdfBuilder) -> None:
        """Storage is content-addressed, so a parser that varied its output
        would store a new object on every re-ingest of the same file."""
        pdf = make_pdf(["alpha", "beta"])

        assert parse(pdf, mime="application/pdf").to_artifact() == (
            parse(pdf, mime="application/pdf").to_artifact()
        )
