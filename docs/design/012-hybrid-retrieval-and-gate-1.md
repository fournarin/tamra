# 012 — Hybrid retrieval and the Gate 1 score

**Status:** Accepted · **Date:** 2026-12-05

## Context

[Record 003](./003-retrieval-and-grounding.md) decided the pipeline: dense top
50 and lexical top 50, fused by reciprocal rank with `k = 60` to a top 20, an
optional reranker, then **Gate 1 — a threshold on score, not a top-*k* cutoff**.
Records [005](./005-thai-text-preprocessing.md) and
[006](./006-clause-composite-encoding.md) put clause composites (`ข้อ21`) in
the index beside their parts and left the lexical query's shape — conjunction,
disjunction, weighting — to retrieval.

Implementing it raised one question record 003 did not answer, and it is the
important one: **which score does the floor read?**

With the reranker off, which record 003 makes the default, the only score after
fusion is the RRF score — and an RRF score is not a measure of relevance. It is
`Σ 1/(k + rank)`, computed from ranks alone. A document ranked first by both
retrievers scores `2/61` whatever the question was, including a question about
something the corpus never mentions. A floor on that number is a top-*k* cutoff
in disguise, which is the thing record 003 said the floor is not.

## Decision

### The floor reads cosine similarity, carried on every fused candidate

Every candidate, whichever retriever found it, carries the cosine similarity
between its vector and the query's. The dense query returns it directly; the
lexical query computes it in the same SQL statement, so a passage found only
lexically still has one.

**Gate 1 passes when the best cosine among the fused candidates is at or above
the floor.** Otherwise the pipeline abstains without calling the generator.

Cosine is the one score in the pipeline on an absolute scale: it compares the
question to the passage, not the passage to the other passages that happened to
be retrieved with it. `ts_rank_cd` is not — it is unbounded, grows with
document length and term repetition, and with a disjunctive query it is
non-zero for nearly every chunk that shares a function word with the question.

The gate decides whether to answer; it does not filter the evidence. When it
passes, the fused list goes forward in RRF order. A clause matched exactly on
its composite by the lexical half may have an unremarkable cosine, and dropping
it for that would discard the lexical half's whole contribution at the point it
matters.

The floor is configuration (`TAMRA_RELEVANCE_FLOOR`). Its starting value is a
guess, and record 016's harness sweeps it.

### The lexical query is a disjunction, with a query-side stoplist

Search terms come from `to_search_terms()` — the same segmentation as ingest,
per record 005 — and are combined with `|` into a `tsquery` under the `simple`
configuration, ranked by `ts_rank_cd`.

A conjunction is precise and brittle: a ten-word Thai question becomes ten
terms that must all occur in one 128-token child, and natural questions do not
use the document's exact wording. A disjunction recalls, and the composite
keeps clause precision: a question naming `ข้อ 21` contributes `ข้อ21`,
`ข้อ` and `21`, and only clause 21 matches all three.

A disjunction over every term lets `ที่`, `การ` and `ของ` match most of the
corpus, so PyThaiNLP's Thai stopword list is removed **from the query only**.
The index keeps every token, so record 005's symmetry — one segmentation on
both sides — is untouched; the stoplist chooses which of the query's tokens to
search for, not how text is tokenised. A question made entirely of stopwords
falls back to its unfiltered terms rather than to no lexical query at all.

The mode is configuration (`TAMRA_LEXICAL_MODE=or|and`) so the harness can
report both.

### HNSW is asked for enough candidates

pgvector's HNSW scan returns at most `hnsw.ef_search` rows, default 40. A dense
`LIMIT 50` would silently return 40. The dense query runs with
`SET LOCAL hnsw.ef_search` at twice the requested limit.

### Retrieval reads through a `VectorStore` protocol

`dense`, `lexical`, and `documents_in_scope`, implemented by `PgVectorStore`.
Record 001 keeps a second backend testable rather than asserted, which is true
only while fusion and the gates never touch SQL.

### Abstention says what it looked for

The abstention body carries the query after normalisation, its segmentation,
the terms actually searched after the stoplist, the number of `ready`
documents, the floor, and the five nearest misses with document, page, excerpt
and cosine — record 003's three requirements, plus the stoplisted terms, since
a stoplist is a new way for a query to lose a word.

### The reranker is not built in v1

Record 003 described it as built and off by default. No issue in Phase 1 built
it, and its value is a measured claim that needs the harness first. The slot is
after fusion and before Gate 1, and the floor would then read the reranker's
score instead — a different scale, which would need its own sweep.

## Alternatives considered

**A floor on the RRF score.** No new score to compute. Rank-only, so it cannot
tell an answerable question from an unanswerable one — the reason this record
exists.

**Gate on both scores — cosine, or a lexical match above some rank.** Would let
an exact clause hit through when its cosine is low. Needs a lexical threshold on
a score with no absolute scale; revisit if the harness shows clause questions
abstaining at Gate 1.

**Drop sub-floor candidates from the evidence.** Cleaner evidence, and it
removes exactly the lexical-only hits hybrid retrieval exists to add.

**Conjunctive lexical queries.** Record 005 measured that they already
separate clauses without composites. They also miss any question that uses one
word the passage does not.

## Consequences

- **The floor's quality is the embedding model's quality.** Record 009 chose
  the weakest component in the pipeline for reproducibility, and Gate 1 now
  depends on it directly.
- **Gate 1 cannot catch a question about an institution outside the corpus.**
  A question about a real university's minimum load is close in meaning to the
  same clause at a fictional one, and cosine says so. That is Gate 2's problem
  and the generator's, and the harness has a category for it so the result is a
  number rather than a hope.
- The stoplist is PyThaiNLP's and moves with it, like the segmenter.
- A reranker, when built, changes what the floor means and needs a new sweep.
