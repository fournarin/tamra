# 007 — Parsing and the text artifact

**Status:** Accepted · **Date:** 2026-08-05

## Context

[Record 002](./002-data-model-and-ingestion.md) decided that a chunk carries
`char_start`/`char_end` into the document's extracted text, that the extracted
text is written to object storage rather than to a column, and that offsets
rather than page numbers are what let a citation highlight a sentence. It did
not decide what that artifact contains.

That gap is not cosmetic. The artifact is the coordinate system every citation
in the product is expressed in. Whatever it holds after this record is what
`char_start` counts from, and any later change to how the text is produced
invalidates every offset already stored.

Three things are undecided and all three are load-bearing:

1. **What is in the artifact.** Record 002 says "extracted text". The parser
   also produces a page→offset map, and nothing yet says where that lives.
2. **What normalisation the text has had.** Whatever it is, it is frozen: the
   offsets are indices into the normalised form, so normalising later moves
   every citation.
3. **How pages are joined.** Page boundaries fall mid-sentence in a regulation,
   and the separator chosen becomes a permanent feature of the text that
   segmentation and chunking both see.

## Decision

### The artifact is one JSON document, not a text file

`documents.text_storage_key` points at:

```json
{
  "parser_version": "pypdf-6.14.2+pdfplumber-0.11.10",
  "text": "…",
  "pages": [[0, 1842], [1842, 3611], …]
}
```

`pages[i]` is the half-open `[start, end)` range of page *i+1* within `text`.

The alternative — a plain text file, with the page map either discarded or
stored beside it — is simpler to read with `cat` and worse in three ways that
matter more.

**The offsets, the text they index, and the parser that produced them travel
together.** Record 002 records `parser_version` on the document row and warns
that offsets from a previous parser become wrong. With the version inside the
artifact, a citation resolver can check that the artifact it fetched was
produced by the parser the offsets assume, instead of trusting that two rows
were updated together.

**Re-chunking does not require re-parsing.** Phase 2 sweeps chunk size across
the corpus. Chunking needs the page map to fill `page_from`/`page_to`; if the
map is not stored, every point on that sweep re-parses every PDF. The text is
already being stored, so carrying the map costs a few hundred bytes per
document.

**One key, one fetch, one consistency boundary.** A second artifact would need
a second column, a second write to fail halfway through, and a rule about what
to do when one is present and the other is not.

### Normalisation happens once, at parse time, and is minimal

Applied per page before anything is joined:

1. Unicode NFC.
2. Line endings to `\n`.
3. Trailing whitespace stripped per line — PDF extraction produces a great deal
   of it, and it would otherwise land inside chunk spans.
4. A leading byte-order mark dropped.

Nothing else. No de-hyphenation, no collapsing of internal whitespace, no
smart-quote folding. Each of those is a defensible readability improvement and
each moves the text further from what the reader sees in the source document,
which is the thing a highlighted citation is supposed to correspond to.

**Nothing downstream may alter the text.** Chunking slices it, segmentation
([record 005](./005-thai-text-preprocessing.md)) normalises on its own path to
`lexeme_source` and never writes back. This record and 005 are the same rule
applied at two ends: the text that offsets index is written once and is
thereafter read-only.

### Pages are joined with a single newline

`text` is the pages concatenated in order with `"\n"` between them, and the
page map is built from the resulting positions.

This inserts a break that the document does not have whenever a sentence runs
across a page boundary. The alternative — joining with nothing — would weld the
last word of one page to the first of the next, which is worse: it produces a
token that exists in no dictionary and cannot be searched for, rather than a
break at a place a reader would accept.

### pypdf, with pdfplumber per page when pypdf finds nothing

pypdf is fast and handles the great majority of a regulation cleanly.
pdfplumber is slower and better at pages whose text is positioned rather than
flowed. Running pdfplumber over everything would pay its cost on every page to
rescue a few.

The trigger is per page and deterministic: if pypdf yields no non-whitespace
text for a page, that page is re-extracted with pdfplumber. Not a heuristic
about "layout-heavy", which would need a threshold nobody can defend and would
make extraction depend on a tuning constant.

`parser_version` names both libraries unconditionally, because either may have
produced any given page and the string has to be enough to decide whether a
stored offset is still valid.

### No OCR, and zero extractable text is permanent

[Record 004](./004-corpus-domain.md) chose a corpus of published regulations
partly because they are already structured, which removed an OCR problem this
project would not have solved well. Adding OCR back would reintroduce it for
documents the corpus is not supposed to contain.

So a document with no extractable text anywhere is a `permanent` failure under
record 002's taxonomy — reported with the reason, never retried. Retrying it
would convert a two-second error message into a ninety-second one and bury the
cause.

The three failures a parser actually meets, all verified against the libraries:

| Condition | Detected as | Kind |
| --- | --- | --- |
| Encrypted | `is_encrypted`, then `FileNotDecryptedError` | permanent |
| Not a PDF, or truncated | `PdfStreamError` | permanent |
| Parses, no text on any page | empty result after fallback | permanent |

An individual blank page is not a failure. `extract_text()` returns `''` for
one, verified, and a regulation with a blank verso is ordinary.

## Alternatives considered

**Plain text artifact, page map discarded.** The smallest thing that works, and
it makes `page_from`/`page_to` unfillable on any re-chunk that does not also
re-parse. Phase 2's chunk-size sweep is exactly that operation.

**Plain text artifact, page map in a second object.** Keeps the text greppable.
Adds a column, a second write, and a partial-failure state where one exists and
the other does not — for data whose only consumer reads both together.

**Page map in a database column.** Small, and it puts a JSON blob that grows
with page count on a row that every document query touches, which is the thing
record 002 moved the text out of the database to avoid.

**Aggressive normalisation — de-hyphenation, whitespace collapsing.** Produces
text that reads better and highlights worse. A span computed against collapsed
whitespace does not line up with the source document a user is looking at, and
the citation is the product.

**pdfplumber everywhere.** Better extraction, uniformly, at several times the
cost per page and with no fallback left when it fails. Reconsider if the
evaluation harness shows extraction rather than retrieval is what limits
answers.

**OCR for scanned pages.** Would widen the corpus to scanned documents. It also
makes offsets approximate, which quietly weakens the one property this design
is built around, and record 004 already chose a domain where it is not needed.

## Consequences

- **The artifact format is now a compatibility surface.** Anything that reads a
  citation reads this JSON. Changing its shape is a migration of stored
  artifacts, not an edit to a parser.
- **A word split across a page boundary is not recoverable.** It becomes two
  tokens either side of a newline, and lexical search will not find it. Bounded
  at one occurrence per page break, and the dense half of retrieval is
  unaffected.
- **`parser_version` is now two library versions.** Either bump invalidates
  stored offsets, so the string will change more often than the parsing code
  does, and each change means re-ingesting the documents that carry the old one.
- **Citation resolution parses JSON rather than slicing a file.** For a
  few-hundred-kilobyte document this is milliseconds, and it buys the integrity
  check the plain file could not offer.
- **Extraction quality is now a measured claim nobody has measured.** The
  pypdf-first decision rests on an argument about cost, not on numbers. Phase 2
  is where a page that extracted badly stops being invisible.
