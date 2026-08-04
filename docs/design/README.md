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
| [005](./005-thai-text-preprocessing.md) | Thai text preprocessing | Accepted |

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
