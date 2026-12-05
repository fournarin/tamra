# Changelog

All notable changes. Versions follow [Semantic Versioning](https://semver.org/);
every number quoted here comes from a script in the repository.

## [1.0.0] — 2026-12-05

The first release that answers a question. Phase 1 of the plan is complete and
Phase 2's evaluation harness exists; the results are in
[`evals/results/summary.md`](./evals/results/summary.md).

### Added

- **Ingestion worker** (#12) — an arq job running the record-002 state machine;
  each stage commits what the next needs, so a killed worker resumes instead of
  restarting. Errors are classified, and an unclassified one is never retried.
  Record 011.
- **Document API** (#13) — raw-body upload with type and size refused from the
  headers before the body is read; listing, the text artifact for citation
  resolution, and job progress over server-sent events.
- **Hybrid retrieval** (#14) — pgvector cosine and Postgres full-text search
  over segmented Thai, fused by reciprocal rank, behind a `VectorStore`
  protocol. Record 012.
- **Gate 1** (#15) — an absolute relevance floor on cosine similarity, not on
  the rank-only fused score, with an abstention that shows the segmented query,
  the documents in scope and the nearest misses. Floor 0.65, set by the first
  sweep under a rule fixed in advance. Records 012, 016, 017.
- **Grounded generation** (#16) — parent expansion, a UTF-8 byte budget that
  bounds tokens from above, numbered evidence, Ollama by default and any
  OpenAI-compatible server by configuration. Record 013.
- **Gate 2** (#17) — answers without a valid citation are rejected; invented
  markers are removed from the text. The stream is withheld until the first
  valid citation, so an uncited answer is never shown, even while streaming.
- **Chat sessions and the ask endpoint** (#18) — JSON or SSE from one route;
  every turn persisted with its outcome, citations and retrieval report.
- **Password auth** (#19) — stdlib scrypt and opaque Redis sessions; a startup
  guard refuses `AUTH_REQUIRED=false` in production. Record 014.
- **Web app** (#20) — chat with streaming answers, citation chips that open the
  source at the cited span, abstentions rendered as results; upload with live
  progress; documents; login. No build step; type-checked in CI. Record 015.
- **Evaluation harness** — `python -m tamra.eval`: 38 answerable and 40
  must-abstain questions, deterministic scoring, a floor sweep, and
  `scripts/retrieval-ablation.sh`. Record 016.
- **Corpus** — three synthetic regulations for fictional universities, built as
  near-duplicates with offset clause numbering. Record 010.
- Design records 010–017.

### Fixed

- `docker compose up -d --build --wait` failed with "image already exists":
  two services built and tagged the same image (#40).
- The embedding provider counted tokens with a tokenizer that truncates at 128,
  so no chunk could ever look oversize to the chunker (#42).
- CI now runs the record-009 measurements against a cached model instead of
  skipping them (#39).

## [0.0.1] — 2026-08-04

Skeleton, CI, design records 000–003.
