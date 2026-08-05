# 008 — Chunking

**Status:** Accepted · **Date:** 2026-08-05

## Context

[Record 002](./002-data-model-and-ingestion.md) decided the shape: children of
roughly 300 tokens are embedded and retrieved, parents of roughly 1200 are what
generation reads, linked by one self-referencing foreign key. It gave the
reason — small chunks retrieve precisely and generate from truncated context,
large chunks do the reverse — and stopped there.

Four things it left open, and each of them can be got wrong without anything
failing:

1. **What a token is.** "Roughly 300 tokens" is not a quantity until something
   counts. For Thai the candidates differ by a factor of three, and the number
   is written to `chunks.token_count`, which record 003 packs a context budget
   from.
2. **Where a split is allowed to fall.** A regulation is a numbered structure
   and cutting between `ข้อ 21` and the sentence it governs produces a chunk
   that retrieves well and answers nothing.
3. **What happens when one structural unit is larger than the budget.**
4. **What guarantees a chunk's offsets still mean something** once it has been
   split, nested, and written to two different rows.

## Decision

### The offsets contract comes first

For every chunk, parent or child:

```
artifact.text[chunk.char_start : chunk.char_end] == chunk.text
```

exactly — not stripped, not normalised, not approximately. And every child's
span lies inside its parent's.

This is stated before anything else because it is the property the product
rests on and the one most able to break in silence. A chunker that trims
whitespace after computing an offset, or that rebuilds text by joining lines it
had split, produces citations that land a few characters off — and a highlight
that is nearly right looks exactly as trustworthy as one that is right.

Chunks are therefore produced **as spans into the artifact, never as strings**.
The text on a chunk row is a slice taken at the end, from the offsets, rather
than a value carried along and offsets computed to match it. Getting this
backwards is the single most likely way to break the contract, because the code
that does it reads perfectly well.

### A token is what the embedding model counts

`token_count` is measured with the tokenizer of the embedding model in
[record 001](./001-tech-stack.md)'s active profile.

The alternative candidates are all cheaper and all measure the wrong thing. The
question that decides whether a child chunk is the right size is *does the
embedder see all of it* — a child longer than the model's input limit is
truncated, silently, and the vector then represents a prefix while the row
claims the whole passage. Counting with anything other than the model that does
the truncating cannot answer that.

The chunker does not import a tokenizer. It takes a counting function, so it
stays pure, testable, and free of a model download; the embedding work in the
next issue supplies the real one. Until then the default is the segmenter's
token count from [record 005](./005-thai-text-preprocessing.md) — already a
dependency, deterministic, and a defensible proxy for Thai, but **a proxy**, and
swapping it re-chunks the corpus.

`token_count` is not the generator's count and must not be trusted as one.
Record 003 packs a context budget at query time from at most a handful of
passages; that step re-counts with the model that is about to read them. Storing
one number and using it for two tokenizers is how a context budget overflows in
production and nowhere else.

### Splits follow structure, and a heading never leaves its body

The document is first cut into **sections** at heading lines, and only then into
parents and children. A section boundary is always a chunk boundary; a chunk
boundary is not always a section boundary.

A heading is a line that opens with one of `หมวด` `ข้อ` `มาตรา` `ภาค` `ตอน`
`ลักษณะ` and a number, or a Markdown ATX heading. Deliberately **not** the full
marker set that [record 005](./005-thai-text-preprocessing.md) recognises for
clause composites: `วรรค` and `อนุมาตรา` are references that appear mid
sentence, and treating them as headings would split inside the sentence that
cites them.

A heading is never the last line of a chunk. If the budget runs out at a
heading, the heading moves to the next chunk with the body it introduces. A
chunk ending in `ข้อ 22` and nothing else retrieves on `ข้อ 22` and then answers
with the text of clause 21 — fluent, cited, and wrong, which record 004 names
as the failure this corpus was chosen to expose.

### Tables are kept whole, by a heuristic that is allowed to be wrong

A table split across chunks is the case record 002 named for wanting large
parents: half a rate table generates a confident answer from the half that was
retrieved.

Two shapes are treated as one indivisible block: a run of Markdown pipe rows,
and a run of lines each containing two or more runs of two or more spaces —
which is what column layout becomes once a PDF has been flattened to text
(record 007 keeps internal whitespace precisely so this signal survives).

The second is a heuristic and it has a false positive: a run of short
centre-aligned lines looks like columns. The consequence is a chunk that is
larger than it should be, not a lost boundary, so it fails towards the safer
side. A block that is larger than the parent budget on its own is split anyway
— a chunk that cannot be embedded is worse than a table in two pieces.

### Overflow has a fixed ladder

When a unit does not fit, split at the first level that yields something small
enough, in this order:

```
section  →  blank-line paragraph  →  line  →  hard cut at the budget
```

Fixed rather than adaptive because the rung a document lands on is diagnostic:
a corpus that reaches "hard cut" often has structure the parser is failing to
preserve, and that shows up as a countable statistic rather than as vague
disappointment with retrieval.

## Alternatives considered

**Count tokens with the segmenter, permanently.** No model to load, no download,
one tokenizer across ingest and retrieval, and it cannot answer the only
question that matters at ingest — whether the embedder saw the whole chunk.
Kept as the default until the embedding profile exists, and recorded as a proxy
so the number is not mistaken for the real one.

**Count characters.** Cheapest, and roughly proportional within one script. Thai
and English do not share the ratio, and the corpus mixes them in one document.

**Fixed-size windows with overlap.** The standard approach, needs no structure,
and is genuinely robust to bad parsing. It also cuts clause boundaries at
arbitrary points, which in this corpus is the difference between citing `ข้อ 21`
and citing the rule beside it. Overlap hides the damage by making the wrong
chunk contain part of the right one, which is worse than a clean miss because
the citation still resolves.

**Semantic chunking by embedding similarity between sentences.** Boundaries that
follow meaning rather than layout, and no heading rules to maintain. It needs
the embedder at chunk time, makes chunking non-deterministic across model
changes, and is a quality claim with no way to check it until Phase 2. The
structure in a regulation is explicit; inferring it would be work done to
recover something the document already states.

**One chunk per `ข้อ`, no size budget.** Follows the document exactly. Clause
lengths in this corpus range from one line to several pages, so children stop
being uniform and the vector index holds a mixture of precise and blurry
entries — the problem record 002 split the sizes to avoid.

## Consequences

- **The corpus must be re-chunked when the embedding profile changes.** The
  budget is denominated in that model's tokens, so a profile switch changes what
  fits. `documents.embedding_profile` already records which one produced a row.
- **Chunk sizes are provisional until the real counter is wired in.** Everything
  ingested before then carries counts from a proxy, and re-chunking is the fix
  rather than a correction factor.
- **The table heuristic will merge things that are not tables.** It errs towards
  oversized chunks, which the parent budget absorbs, and it is a rule in one
  place rather than a judgement spread through the splitter.
- **Structure-first splitting depends on the parser preserving structure.**
  Record 007 chose minimal normalisation partly for this; a future decision to
  collapse whitespace would take the table signal with it, and this record is
  where that cost lands.
- **Sections that hard-cut are a measurable defect, not an accepted outcome.**
  The ladder makes the count available; nothing yet reports it, and Phase 2 is
  where it stops being invisible.
