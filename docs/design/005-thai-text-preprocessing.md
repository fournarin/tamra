# 005 — Thai text preprocessing

**Status:** Accepted · **Date:** 2026-08-04

## Context

[Record 002](./002-data-model-and-ingestion.md) decided *that* Thai is
segmented before it reaches Postgres full-text search, and where the output
lives: `chunks.lexeme_source`, with `tsv` generated over it under the `simple`
configuration. [Record 003](./003-retrieval-and-grounding.md) pinned that ingest
and query must pass through the same entry point, because segmenting one side
and not the other produces zero matches and no error.

Neither record decided *how*. Four questions were left open, and they cannot be
deferred any further, because the answers are written into `lexeme_source` at
ingest time — changing them later costs a re-ingest of the corpus:

1. Which segmenter, at what cost to the five-minute quickstart in
   [record 001](./001-tech-stack.md).
2. What normalisation runs first, and what it is allowed to touch.
3. How clause identifiers survive tokenisation. Record 004 makes this the
   reason the lexical half exists: `ข้อ 21` and `ข้อ 22` differ by one
   character and mean different things.
4. Where the segmenter version is recorded, so a dependency bump that shifts
   tokenisation is detectable rather than silent.

The premise was measured against the running database rather than assumed:

```
to_tsvector('simple', 'การลงทะเบียนเรียนล่าช้า')    → 'การลงทะเบียนเรียนล่าช้า':1
to_tsvector('simple', 'การ ลงทะเบียน เรียน ล่าช้า')  → 'การ':1 'ลงทะเบียน':2 'เรียน':3 'ล่าช้า':4
```

## Decision

### One entry point, in a package that belongs to neither side

Preprocessing lives in `src/tamra/text/`, not under `ingest/` or `retrieval/`.
Placing it in either would make the other import across a package boundary, and
the first time query-side behaviour needed adjusting, the cheap move would be a
local variant rather than a change to the shared function. That variant is the
failure record 003 named. A package owned by neither side makes the sharing
structural instead of a convention someone has to remember.

The entry point produces a token list and the segmenter version. Two thin
renderings sit on top of it — space-joined text for `lexeme_source`, and terms
for a `tsquery` — and both are derived from the same call. Building a query
without going through the same segmentation is not a discipline to maintain; it
is an import that does not exist.

### Engine: PyThaiNLP `newmm`

Dictionary-based maximal matching, shipped inside PyThaiNLP. No model download,
no GPU, no warm-up, and deterministic — the same input produces the same tokens
on every run and every machine.

That last property matters more here than accuracy does. `lexeme_source` is
written at ingest and queried months later; a segmenter whose output depends on
a model file, a random seed, or a hardware path is one that can silently
disagree with the index it built. And record 001's binding constraint is that a
reviewer gets from `git clone` to an answer in under five minutes: a first-run
model download sits directly on that path.

The corpus argues the same way. Regulations are written in formal, registered
vocabulary, which is what a dictionary segmenter handles best. The
out-of-dictionary terms in this domain are institution names and clause
identifiers — and identifiers are covered explicitly below, so `newmm`'s
weakness lands where it costs least.

### Normalisation is confined to the lexeme path

**Normalisation never touches `chunks.text`, and never runs before character
offsets are computed.**

This is the load-bearing rule of the record. `pythainlp.util.normalize()`
changes character counts, verified:

```
'เก้้ด'          → 'เก้ด'        len −1   doubled tone mark collapsed
'กะะ'            → 'กะ'          len −1   doubled vowel collapsed
'การ​งาน'   → 'การงาน'      len −1   ZWSP removed
'กำ่'            → 'ก่ำ'          len  0   tone/vowel reordered
```

`chunks.char_start` / `char_end` are offsets into the extracted-text artifact
(record 002). If normalisation were applied to the text those offsets index,
every citation would point a few characters off, drifting further into each
document — wrong in the way that is hardest to notice, because the highlighted
span would still look approximately right. `lexeme_source` being a separate
column is what makes this structurally impossible rather than merely avoided.

The pipeline, applied identically at ingest and at query:

1. Unicode NFC.
2. Remove zero-width and non-breaking separators — ZWSP `U+200B`, ZWNJ
   `U+200C`, NBSP `U+00A0`. `normalize()` handles the first two; NBSP it leaves
   alone, verified, so it is stripped explicitly.
3. `pythainlp.util.normalize()` for tone-mark and vowel ordering.
4. Thai digits to Arabic, via `thai_digit_to_arabic_digit`. `normalize()` does
   not do this, verified: `normalize('ข้อ ๒๑')` returns `'ข้อ ๒๑'` unchanged.
5. Segment with `newmm`.

Case folding is deliberately absent. `to_tsvector('simple', …)` already
lowercases, on both the indexed and the queried side, and doing it twice creates
a second place the two sides can diverge when only one gets updated.

NFC is a no-op for Thai specifically — Thai has no precomposed combining
sequences in Unicode, verified — and is kept for the Latin that shares the
corpus.

### Identifiers: emit the composite *and* its parts

After segmentation, `ข้อ 21` is two tokens. Verified:

```
'ข้อ 21 วรรคสอง'  → ['ข้อ', '21', 'วรรค', 'สอง']
'ข้อที่ 21'        → ['ข้อ', 'ที่', '21']
'ข้อ ๒๑'          → ['ข้อ', '๒๑']
'ข้อ21'           → ['ข้อ', '21']
```

Whether that is enough depends on a decision this record does not own. Under
`AND` semantics it already separates the clauses — verified,
`to_tsvector('simple','ข้อ 22') @@ plainto_tsquery('simple','ข้อ 21')` is false.
Under `OR` semantics, which the lexical half may want for recall on
natural-language questions, `ข้อ 21` matches `ข้อ 22` through the shared token
`ข้อ`. Choosing between them is a retrieval decision that belongs to hybrid
retrieval and needs evaluation numbers to settle.

Deferring the whole question is not available, because tokenisation is written
into `lexeme_source` at ingest. So the data and the policy are separated:

**Preprocessing emits `ข้อ_21` *and* `ข้อ` *and* `21`.** All three go into the
index. Retrieval later chooses which to query — a composite for precision, the
parts for recall, or a weighting between them — without re-ingesting anything.
Preprocessing's job is to make the choice available, not to make it.

A composite is only worth having if surface variants collapse onto the same one.
`ข้อ 21`, `ข้อที่ 21`, `ข้อ ๒๑`, and `ข้อ21` all name the same clause; if they
produced four different composites, the composite would match only documents
that happened to be typed the way the question was — worse than no composite,
because it would appear to work. Recognition therefore runs over the normalised
token stream and accepts:

- **Markers** — `ข้อ` `หมวด` `มาตรา` `ภาค` `ตอน` `ลักษณะ` `วรรค` `อนุมาตรา`,
  with or without a following `ที่`. The tokeniser is not consistent about that
  particle — `ข้อที่ 21` splits to `['ข้อ', 'ที่', '21']` while `ตอนที่ 3`
  yields `['ตอนที่', '3']`, both verified — so both shapes are matched.
- **Numbers** in three surface forms: Arabic `21`, Thai `๒๑` (already folded to
  Arabic by step 4), and Thai spelled ordinals `หนึ่ง`–`สิบ`. The last exists
  for `วรรค`, which is conventionally spelled and effectively never written
  `วรรค 2`; `วรรคสอง` segments to `['วรรค', 'สอง']`, verified, so the pair is
  recognisable and folds to `วรรค_2`.

The composite takes the number as the segmenter produced it, so `ข้อ 21.3`
yields `ข้อ_21.3` and is correctly distinct from `ข้อ_21`. A query for `ข้อ 21`
will not match `ข้อ 21.3` on the composite — which is the intended behaviour for
a token whose purpose is to not conflate clauses — and still matches on the
parts, which is why emitting both is what makes this safe.

### The segmenter version is recorded per document

A new column, `documents.segmenter_version`, beside `parser_version`. Both name
a tool whose output the rows depend on and whose upgrade invalidates them; the
symmetry is the point. Value shape: `pythainlp-5.3.5/newmm`.

A module constant would say which version is current. Only a column says which
documents were indexed under which — and that is the question actually asked
after a bump, because it decides what has to be re-ingested rather than whether
anything does.

Alongside it, a test pins the tokenisation of a fixed set of phrases. Record 002
already noted that a PyThaiNLP upgrade can shift lexical results with no change
to this codebase; the pinned test is what makes that arrive as a red build
instead of a quiet regression, and the column is what scopes the repair.

This is a data-model change, and it ships as migration `0002` in the same pull
request as the code — the issue's completion condition is that the version is
recorded, and splitting it would merge that condition half-met.

## Alternatives considered

**`attacut` or `deepcut` as the segmenter.** Better on out-of-dictionary words,
which is the real weakness of `newmm`. Both add a model artifact to the first
run, and `deepcut` pulls in a deep-learning runtime for one function. The
quickstart constraint in record 001 is not a preference to trade against here —
it is the difference between a demo that runs and a screenshot. Revisit if
Phase 2 shows segmentation, rather than ranking, is what limits lexical recall.

**Normalise the document text itself, so one canonical form exists everywhere.**
Genuinely simpler: no second representation, no risk of the two drifting. It
also destroys the character offsets that make a citation resolve to a sentence
rather than a page, which record 002 identified as most of whether a user trusts
the citation. Rejected on that alone.

**Honour ZWSP as an author-supplied word boundary.** Some Thai documents use it
deliberately as a soft word breaker, which makes it real evidence about where
words end — better evidence than a dictionary in the cases where it appears. It
is also invisible, and a human typing a question never produces it. Honouring it
at ingest and not at query would tokenise the two sides differently, which is
precisely the failure this record exists to prevent. Stripped on both sides
instead.

**Emit only the composite, dropping `ข้อ` and `21`.** Smaller index, and it
forces identifier matching to be exact. It also bakes a retrieval policy into
the stored data: a later decision that identifiers should contribute to recall
rather than only to precision would require re-ingesting the corpus to act on.

**Emit only the parts, no composite.** The status quo, and verified sufficient
under `AND`. Rejected because whether the lexical half is `AND`, `OR`, or
weighted is unsettled and should be settled by evaluation numbers — not
foreclosed by the shape of a column written months earlier.

**Defer identifiers entirely to hybrid retrieval.** The cleanest scope boundary
and the wrong one, for the same reason: retrieval can change its query at will,
but it cannot change what was tokenised into the index without a re-ingest.

**A Thai text-search dictionary inside Postgres.** The architecturally correct
answer — segmentation would live next to the index that depends on it, and the
two could not disagree. It requires a compiled extension in the database image,
which the pgvector base does not carry, and building one is a larger project
than the pipeline it would serve.

## Consequences

- **Retrieval now depends on a dictionary, and its errors are silent.** A term
  outside `newmm`'s dictionary is split at the wrong boundary with no signal.
  The pinned test detects *changes* to tokenisation, not *wrongness* — only the
  Phase 2 evaluation over the golden set can measure that, and until it exists
  this record's engine choice is argued, not demonstrated.
- **The segmenter's unit is a dictionary entry, not a word.**
  `การลงทะเบียนเรียนล่าช้า` yields `['การ', 'ลงทะเบียนเรียน', 'ล่าช้า']` —
  three tokens, because `ลงทะเบียนเรียน` is one entry. Queries match on entries,
  so a question phrased with a finer compound than the document used will miss
  lexically and rely on the dense half. This is the kind of asymmetry the hybrid
  design exists to absorb.
- **`ข้อ 21/1` collapses to `ข้อ_21`.** `newmm` splits it into `['ข้อ', '21',
  '/1']`, verified, so the slash-inserted clause — a distinct provision in Thai
  legal drafting — produces the same composite as its base. This is a real
  conflation of exactly the kind this record set out to prevent, it is not fixed
  here, and it is filed as a follow-up rather than left implicit.
- **The marker list is hand-written and will be incomplete.** A regulation using
  a marker not on it produces no composite. Degraded rather than broken, since
  the parts are still emitted, and extending the list costs one line plus a
  re-ingest of the affected documents.
- **`lexeme_source` is larger than the text it derives from** — space-joining
  plus composites. Bounded and cheap at this corpus size; worth re-checking if
  the corpus grows by an order of magnitude.
- **A PyThaiNLP bump becomes a decision.** The pinned test goes red,
  `segmenter_version` says which documents were built under the old tokeniser,
  and re-ingesting them is an explicit act. The alternative was retrieval
  quality moving because a lockfile did.
