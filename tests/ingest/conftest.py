"""PDFs built in-process rather than checked in.

A fixture PDF in the repository would be a binary blob nobody can review in a
diff, and `data/corpus/SOURCES.md` exists so that no document arrives without a
provenance line. Building them here keeps both problems away and makes the shape
of each test document readable in the test that uses it.
"""

import io
from collections.abc import Callable, Sequence

import pytest
from pypdf import PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

PdfBuilder = Callable[[Sequence[str]], bytes]


@pytest.fixture(scope="session")
def make_pdf() -> PdfBuilder:
    """One page per string, each drawn as a single line of text."""

    def build(pages: Sequence[str]) -> bytes:
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        for body in pages:
            # Helvetica cannot draw Thai, and the extraction path is what is
            # under test rather than the font stack, so pages are drawn in
            # Latin and the Thai cases go through the text and Markdown
            # parsers, which take bytes directly.
            pdf.drawString(72, 780, body)
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    return build


@pytest.fixture(scope="session")
def blank_pdf() -> bytes:
    """Two pages, no text objects at all — a scan-shaped document."""
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture(scope="session")
def encrypted_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt("secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
