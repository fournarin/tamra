# 002 — Data model and ingestion

**Status:** Accepted · **Date:** 2026-08-04

## Context

Ingestion turns an uploaded file into rows that retrieval can search. The
schema is therefore not an independent decision — it is determined by what
[record 003](./003-retrieval-and-grounding.md) needs at query time. The two
records were written together for that reason.

Three requirements drive everything here:

1. A citation must resolve to an exact span of an exact page, because a
   citation the user cannot verify in one click is decoration.
2. Retrieval is hybrid — dense *and* lexical — and the corpus is mixed Thai and
   English. Postgres cannot tokenise Thai on its own.
3. Ingesting a large PDF takes minutes. It must survive a worker restart,
   report progress, and never silently produce a half-indexed document.

## Decision

### Schema

Eight tables. The two that carry the design are `documents` and `chunks`.

```
documents   id · sha256 (unique) · title · filename · mime · storage_key
            page_count · status · uploaded_by · created_at

chunks      id · document_id · parent_id (self-FK, null for parents)
            ordinal · text · token_count
            page_from · page_to · char_start · char_end
            embedding vector(1024)     -- children only
            lexeme_source text          -- segmented text, children only
            tsv tsvector GENERATED      -- indexed with the 'simple' config

ingest_jobs id · document_id · state · stage · progress · attempt
            error_kind · error_detail · idempotency_key (unique)

users · chat_sessions · messages · message_citations · audit_log
```

`message_citations` stores the document reference and span alongside
`chunk_id` rather than only pointing at the chunk. Re-ingestion rewrites
chunks, so a citation resolvable only through a live chunk row would break on
every re-index, and an answer would quietly lose the evidence it was accepted
on.

`messages.outcome` records which gate a turn ended at — answered, abstained for
want of evidence, or abstained because the answer cited nothing that was
provided. That column is what makes false-answer rate a query rather than a
log-scraping exercise once the evaluation harness exists.

**`char_start` / `char_end` are offsets into the document's extracted text**,
which is written to object storage as an artifact at parse time rather than
kept in a database column. The database stays small enough to keep in memory;
the artifact is fetched only when a user actually clicks a citation. Storing
offsets rather than page numbers is what allows the UI to highlight the exact
sentence a claim came from.

### Parent/child chunking

Children (~300 tokens) are embedded and retrieved. Parents (~1200 tokens) are
what gets sent to the model.

Small chunks retrieve precisely — a 1200-token chunk about a whole procedure is
a blurry vector that matches everything and nothing. Large chunks generate
well — a 300-token fragment often cuts a table or a warning in half, and the
model answers from a truncated context without knowing it.

Using different units for the two jobs costs one self-referencing foreign key
and one expansion step after retrieval. Both are cheap. Only children carry an
embedding, so the vector index stays proportional to the retrievable set.

### Thai text and Postgres full-text search

Postgres ships no Thai configuration, and Thai does not put spaces between
words. `to_tsvector('simple', 'เครื่องจักรหยุดทำงาน')` produces **one** token
for a phrase containing at least three. Lexical search over Thai is not merely
weak in the default setup — it does not function.

At ingest time, Thai runs is segmented with PyThaiNLP and stored space-joined
in `lexeme_source`. `tsv` is a generated column over that with the `simple`
configuration. English passes through the same path unchanged, so a document
mixing both languages needs no special case.

The segmenter must be used identically at query time. Segmenting one side and
not the other is a bug that produces no error and no results — record 003 pins
the shared entry point.

### Ingestion is a state machine

```
pending → parsing → chunking → embedding → indexing → ready
                                                    ↘ failed
```

Each transition commits before the next stage begins. The job row is the only
source of truth for progress, which means the API reports status by reading one
row and a restarted worker resumes at a known stage instead of starting over.

**Errors are classified, not counted.** `error_kind` is `transient` or
`permanent`:

- *transient* — embedding backend unreachable, database timeout, storage
  5xx → retry with exponential backoff
- *permanent* — encrypted PDF, unsupported type, zero extractable text → fail
  immediately, surface the reason to the user, do not retry

The default behaviour of most job queues is to retry everything a fixed number
of times. Applied to a corrupt file, that converts a two-second error message
into a ninety-second one and buries the cause under identical stack traces.

### Idempotency

`documents.sha256` is unique. Re-uploading a byte-identical file returns the
existing document rather than indexing it twice. `ingest_jobs.idempotency_key`
is unique, so a retried API call attaches to the running job instead of
starting a second one.

## Alternatives considered

**Extracted text in a database column.** Simpler — no artifact to fetch, no
second store to keep consistent. It also puts hundreds of kilobytes of text on
every row that any query might touch, for data read only when a user clicks a
citation. Offsets into a stored artifact keep the hot path small.

**One chunk size.** One table, no expansion step, and a single parameter to
tune. It forces a choice between retrieving precisely and generating with
enough context, and the corpus contains both short specifications and long
procedures — no single size is right for both.

**Elasticsearch for the lexical half.** Real Thai analysers, better ranking
primitives, mature tooling. It is also a second service, a second consistency
boundary, and a second thing to run for a demo that must start in under five
minutes. Postgres FTS with pre-segmented input is worse at lexical search and
sufficient to prove the hybrid design; if evaluation shows the lexical half is
the bottleneck, that finding is the argument for changing it.

**Segmenting Thai at query time only, indexing raw.** Half the cost, and
broken — the index and the query would tokenise differently, so nothing would
match.

**Storing page numbers instead of character offsets.** Enough for "see page 7",
which is what most RAG demos cite. Not enough to highlight the sentence, and
the difference between the two is most of whether a user trusts the citation.

## Consequences

- Retrieval quality now depends on a segmenter. A PyThaiNLP upgrade can change
  tokenisation and shift lexical results without any change to this codebase.
  The evaluation suite in Phase 2 is what will detect that.
- Character offsets are fragile across re-ingestion: if the parser version
  changes, offsets from a previous run become wrong. Re-ingestion therefore
  rewrites chunks rather than updating them, and the parser version is recorded
  on the document.
- The state machine costs a database round trip per stage. At minutes-long
  ingestion this is irrelevant, and it buys resumability and honest progress.
- `chunks` holds both parents and children, so every query against it must
  filter on `parent_id IS NULL` or its inverse. Easy to forget; the repository
  layer exposes separate methods rather than a shared one with a flag.
