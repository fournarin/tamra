# 016 — The evaluation harness

**Status:** Accepted · **Date:** 2026-12-05

## Context

Every earlier record ends by deferring something to "Phase 2": the floor value
([003](./003-retrieval-and-grounding.md), [012](./012-hybrid-retrieval-and-gate-1.md)),
whether the segmenter limits recall ([005](./005-thai-text-preprocessing.md)),
whether 128-token children fragment too much ([009](./009-embedding-profile.md)),
the lexical query mode (012). `CONTRIBUTING.md` forbids calling a retrieval change an
improvement without before/after figures. None of that means anything until a
harness exists, and its design decides which claims it can support.

Record 003 asked for both directions to be measured: false answers *and* false
abstentions. Optimising one alone is how the design gets gamed — a system that
refuses everything never answers wrongly.

## Decision

### Two sets, written against the corpus in record 010

- `evals/golden/answerable.jsonl` — questions the corpus answers. Each names
  the document and clause that answer it and a list of accepted answer strings.
  Categories include direct questions, questions naming a clause number, and
  questions whose answer differs by institution.
- `evals/golden/must_abstain.jsonl` — questions the corpus does not answer, in
  categories that fail for different reasons: a topic absent from every
  document; a real institution outside the corpus; a clause number that does
  not exist; a detail adjacent to something the corpus covers but not covered;
  and questions outside the domain entirely.

The must-abstain set is not smaller than the answerable one, per `CONTRIBUTING.md`.

### Scoring is deterministic; no model judges another

- **Retrieval** (no generator): hit@5, hit@20 and MRR@20 — a hit is a fused
  child from the expected document whose span overlaps the expected clause,
  found by its heading in the extracted text.
- **Gate 1** (no generator): pass rate on answerable questions, block rate on
  must-abstain ones, and the same two numbers swept across floors.
- **End to end** (with the generator):
  - *answer accuracy* — answerable questions that were answered and contain an
    accepted string after digit normalisation;
  - *citation correctness* — answered questions where at least one citation
    overlaps the expected clause in the expected document;
  - *abstention rate* — on must-abstain questions (higher is better) and on
    answerable ones (false abstention, lower is better), with which gate fired.

Record 003 rejected an LLM judge on the relevance decision because it asks the
component under suspicion to certify its own inputs. The same argument applies
to grading answers. String acceptance is crude — a correct answer phrased
unusually is scored wrong — and its errors run in one direction, which makes it
a floor, not an estimate.

### The floor is chosen by a stated rule

The sweep reports Gate 1's pass and block rates for floors from 0.30 to 0.80.
The default floor is the one that maximises their mean — balanced accuracy —
with ties going to the lower floor, because Gate 2 is a second defence behind a
floor that lets too much through and there is none behind one that blocks too
much. A change to the floor is a retrieval change and carries its sweep.

### It runs against an isolated database, through the production path

The harness creates `tamra_eval`, migrates it, ingests `data/corpus/` through
the same pipeline the worker runs, and asks each question through the same
function the ask endpoint calls. It shares no state with a development database
and nothing is mocked.

### Results are files in the repository

`python -m tamra.eval --suite golden` writes `evals/results/retrieval.json`;
`--full` adds `evals/results/full.json`. Both regenerate
`evals/results/summary.md`, which records the corpus size, the models, the
floor and the date beside every number. The README's table is copied from that
file and from nowhere else. Committing the results makes a quality change show
up in a diff, which is what `CONTRIBUTING.md` asks for.

## Alternatives considered

**An LLM judge for answer correctness.** Scores paraphrases fairly. Introduces
a second model's errors into every number, and asks a model to certify a model.

**Retrieval metrics only.** Cheap and deterministic, and blind to the second
failure mode in record 003 — the one that happens after retrieval succeeds.

**Choosing the floor by eye from the curve.** Equivalent at this size, and not
reproducible; a rule can be re-run when the corpus changes.

**Run the harness in CI on every push.** The retrieval suite could; the full
suite needs a generator CI does not have. Deferred: the numbers are committed
and a change shows up in review either way.

## Consequences

- The numbers are only as good as the sets, and both were written by the
  author of the corpus (record 010). The README says so beside the table.
- At this size a single question moves a percentage by two or three points.
  Differences of that order are noise, and the summary prints counts beside
  rates so a reader can see it.
- End-to-end numbers depend on the generator and are reported for the default
  local model, as record 001 requires — not for the best model available.
- String acceptance under-counts correct answers. Reported as a lower bound.
