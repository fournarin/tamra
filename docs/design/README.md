# Design records

One file per decision, numbered in the order it was made. Never edited after
the fact — a decision that turns out wrong gets a new record that supersedes
the old one, and the old one stays put. The point is the reasoning trail, not a
tidy final state.

Every record answers four questions:

1. **Context** — what forced a decision
2. **Decision** — what was chosen
3. **Alternatives** — what was rejected, and the specific reason
4. **Consequences** — what this costs, including what it makes harder

House rule: **the record is written before the code.** If the record is hard to
write, the design isn't ready.

| # | Record | Status |
| --- | --- | --- |
| [000](./000-clean-room-protocol.md) | Clean-room protocol | Accepted |
| [001](./001-tech-stack.md) | Storage, queue, and model stack | Accepted |
| [002](./002-data-model-and-ingestion.md) | Data model and ingestion | Accepted |
| [003](./003-retrieval-and-grounding.md) | Retrieval and grounding | Accepted |
| [004](./004-corpus-domain.md) | Corpus domain | Accepted |
| [005](./005-thai-text-preprocessing.md) | Thai text preprocessing | Accepted, composite notation superseded by [006](./006-clause-composite-encoding.md) |
| [006](./006-clause-composite-encoding.md) | Clause composite encoding | Accepted |
| [007](./007-parsing-and-the-text-artifact.md) | Parsing and the text artifact | Accepted |
| [008](./008-chunking.md) | Chunking | Accepted, child budget superseded by [009](./009-embedding-profile.md) |
| [009](./009-embedding-profile.md) | Embedding profile and the vector write path | Accepted |
| [010](./010-synthetic-corpus.md) | The v1 corpus is synthetic | Accepted |
| [011](./011-ingestion-worker-and-document-api.md) | The ingestion worker and the document API | Accepted |
| [012](./012-hybrid-retrieval-and-gate-1.md) | Hybrid retrieval and the Gate 1 score | Accepted |
| [013](./013-grounded-generation-and-gate-2.md) | Grounded generation and Gate 2 | Accepted |
| [014](./014-chat-and-authentication.md) | Chat sessions and authentication | Accepted |
| [015](./015-web-app.md) | The web app has no build step | Accepted |
| [016](./016-evaluation-harness.md) | The evaluation harness | Accepted |
| [017](./017-gate-1-floor-calibrated.md) | The Gate 1 floor, set by the first sweep | Accepted |

002 and 003 were written as a pair. The schema is decided by what retrieval
needs at query time, so designing them apart would have meant designing one of
them twice.

004 came later and changed the domain their examples were drawn from. The
decisions in 002 and 003 were unaffected — the useful test of whether they were
designed or merely fitted to a corpus — and only their illustrations were
updated. That is a factual correction, not a revision: a decision that turns
out wrong still gets a new record rather than an edit.

005 does not supersede anything. 002 decided that Thai is segmented and where
the result is stored; 003 decided that ingest and query share one entry point.
Neither decided how, and the answers are written into the index at ingest time —
so they had to be settled before the first document was ingested rather than
when retrieval was tuned.

006 is the first record to supersede part of another, and it is worth reading
005 first and in full: the decision 005 made was right and the notation it
chose for that decision was unmeasured, which is a distinction the table above
cannot show. 005 stays as written — the point of these files is the reasoning
trail, and a trail that quietly loses its wrong turns is not one.

009 does the same to a number in 002 and 008, and for a reason 008 supplied
itself: it established that the chunk budget is whatever the embedding model
counts, while still carrying a constant written before any model was chosen.
Naming the model made the constant wrong. Neither earlier record was edited.

010–016 were written together, before the code that completes Phase 1, and
read best in order. 012 is the one to read if only one: record 003 said the
relevance floor is "a threshold on score", and with the reranker off the only
score left after fusion is a reciprocal-rank score that cannot tell an
answerable question from an unanswerable one. 012 says which score the floor
reads instead and why. 013 reconciles streaming with the promise that an
uncited answer is never shown. 014 departs from the issue it implements — no
JWT, no argon2 — and says why writing the record changed the answer.

017 is the first record written from measurements the project itself produced:
it finishes the floor 003 and 012 left open, using the rule 016 fixed in
advance, and checks two of 012's choices against an ablation.
