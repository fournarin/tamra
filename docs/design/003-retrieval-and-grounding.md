# 003 — Retrieval and grounding

**Status:** Accepted · **Date:** 2026-08-04

## Context

This is the record the project exists for. Everything else is plumbing around
the claim in the README: answers cite their sources, and when the corpus cannot
support an answer the system says so instead of producing one.

That claim fails in two distinct ways, and they need different defences:

1. **Nothing relevant was retrieved**, but the pipeline generates anyway,
   because a top-*k* search always returns *k* results — including for a
   question about something the corpus has never mentioned.
2. **Something relevant was retrieved**, and the model answered from its own
   parameters regardless, producing fluent text that the retrieved passages do
   not support.

A single check cannot catch both. The first is a property of retrieval and is
knowable before the model is called. The second is a property of the generated
text and is only knowable after.

## Decision

```
query
  → preprocess          normalise · segment Thai (same entry point as ingest)
  → dense               pgvector cosine, top 50
  → lexical             Postgres FTS over segmented text, top 50
  → RRF fusion          → top 20
  → rerank              cross-encoder, optional, → top 8
  → GATE 1              relevance floor  ─── below floor ──→ abstain
  → parent expansion    children → their parents, deduplicated
  → context packing     token budget, ordered by fused rank
  → generate            numbered evidence, markers required
  → GATE 2              citation enforcement ─── no valid cite ──→ abstain
  → answer + citations
```

### Fusion by reciprocal rank, not by score

`score(d) = Σᵢ 1 / (k + rankᵢ(d))`, with `k = 60`.

Cosine similarity and `ts_rank` are not comparable quantities. Combining them
by weighted sum requires normalising both to a shared scale, and the
normalisation constants depend on the corpus — they drift as documents are
added, silently reweighting the two retrievers. RRF reads only rank order, so
there is nothing to calibrate and nothing to drift.

The cost is real: RRF discards magnitude. A dense hit at cosine 0.95 and one at
0.72 contribute identically if they rank the same. Accepted because a
mis-calibrated weighted sum fails worse and less visibly than a blunt one.

`k = 60` is the value from the original TREC work and is folklore until this
project measures it. Phase 2 sweeps it.

### Gate 1 — an absolute relevance floor

**The floor is a threshold on score, applied after reranking. It is not a
top-*k* cutoff.** If no passage clears it, the pipeline abstains without calling
the model at all.

This is the only gate that cannot be argued around by a persuasive generator,
and it is free — it runs before the expensive call. Every RAG system has a
top-*k*; the floor is what makes *k* stop being a guarantee that something gets
answered.

The threshold starts as a guess. It is a corpus-dependent number and the only
honest way to set it is to measure, which is Phase 2's job: sweep the floor
against the golden set and pick the point on the curve where refusing wrong
answers stops being worth the answerable questions it costs. Recorded here as
an explicitly unfinished decision so the initial constant is not mistaken for a
tuned one.

### Gate 2 — citation enforcement

Evidence enters the prompt numbered:

```
[1] <passage text>
[2] <passage text>
```

The model is instructed to mark every claim with the passage it came from.
After generation:

1. Parse `[n]` markers out of the answer.
2. Drop any `n` outside the provided set — a fabricated marker is a stronger
   signal than a missing one.
3. If no valid marker survives, **reject the answer** and return an abstention.

An answer with zero citations is not a low-confidence answer. It is an answer
the pipeline has no evidence for, and returning it with a caveat attached would
concede the entire premise of the project.

### Abstention says what it looked for

`"ไม่พบข้อมูล"` on its own is a dead end for the user and undebuggable for the
maintainer. An abstention carries:

- the query after preprocessing, including segmentation, so a tokenisation
  problem is visible rather than mysterious
- how many documents were in scope
- the top near-misses with their scores, so "the floor is too high" and "the
  corpus genuinely lacks this" are distinguishable at a glance

This costs one extra response shape and makes the failure mode the most
informative screen in the product.

### Deliberately absent in Phase 1

No query rewriting, no HyDE, no multi-hop, no agentic tool loop, no
LLM-as-judge on the relevance decision. Each adds latency and a failure mode.
None is justified before there is a harness that can show it helps — adding
them first is how a pipeline becomes complicated without becoming better.

The reranker is built but **off by default**, for the same reason: it is the
largest single latency cost in the pipeline, and whether it earns that cost is
a measurement, not an assumption. Phase 2 reports the ablation.

## Alternatives considered

**Weighted score fusion.** More expressive — the weights encode which retriever
to trust for this corpus. Requires calibration that silently goes stale, and a
tuned-then-drifted weighting is harder to notice than a crude one that was
never tuned.

**Dense retrieval only.** Simpler, one index, no segmenter dependency. It fails
precisely where this domain is least forgiving: a regulation is a numbered
structure, and `ข้อ 21` and `ข้อ 22` sit at effectively the same point in vector
space while meaning entirely different things. Clause references are exactly
matchable lexically and near-meaningless to an embedding model. A reader asking
about `ข้อ 21` must not be handed the clause next to it.

**LLM-as-judge for the relevance decision.** Better judgement than a threshold,
in principle. It puts a model call on the critical path of every query, and
asks the component we cannot yet trust to certify its own inputs. Revisit when
the eval harness can score the judge against the golden set.

**Always answer, attach a confidence score.** The common design, and the reason
it is common is that it never has to say no. Users do not read confidence
scores — a hedged wrong answer about whether a grade-point average is below the
dismissal threshold is acted on exactly like a confident one. Abstention has to
be a behaviour, not a number in a corner of the UI.

**Gate 2 only, no floor.** One gate is less machinery, and the citation check
does catch ungrounded answers. It also pays for a model call on every query
that was never answerable, and depends on the generator declining to cite the
irrelevant passages it was handed — which is precisely the behaviour under
suspicion.

## Consequences

- **False abstentions become possible.** The system will sometimes refuse
  questions it could have answered. This is a deliberate asymmetry, not a
  defect, and Phase 2 measures both directions — false-answer rate *and*
  false-abstention rate. Optimising one alone is how this design gets gamed.
- Two gates mean two thresholds and two failure modes to reason about when a
  query behaves unexpectedly. The retrieval report attached to every response
  exists to make which gate fired obvious.
- Query-time preprocessing is now coupled to ingest-time preprocessing. They
  share one entry point; changing it requires re-ingesting the corpus, and the
  embedding profile recorded on each document is what makes that detectable.
- The floor is corpus-dependent. Pointing this system at a different corpus
  requires re-tuning it — a documented operational step, not a defect, and the
  reason the tuning procedure is part of the evaluation harness rather than a
  constant in the source.
