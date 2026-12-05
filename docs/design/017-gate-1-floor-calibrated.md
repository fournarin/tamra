# 017 — The Gate 1 floor, set by the first sweep

**Status:** Accepted · **Date:** 2026-12-05
**Supersedes:** nothing. Records [003](./003-retrieval-and-grounding.md) and
[012](./012-hybrid-retrieval-and-gate-1.md) left the floor's value explicitly
unfinished and named [016](./016-evaluation-harness.md)'s harness as what would
finish it. This record is that, plus the first measurement of two choices 012
made on argument alone.

## Context

The floor shipped at 0.5, a guess. Record 016 fixed the rule for replacing it:
sweep 0.30–0.80 and take the floor that maximises the mean of Gate 1's pass
rate on answerable questions and its block rate on must-abstain ones, ties
going low.

## Decision

**The default floor is 0.65.**

The sweep, from `python -m tamra.eval --suite golden` (38 answerable, 40
must-abstain, three synthetic documents, default embedding profile):

| Floor | Answerable pass | Must-abstain block | Balanced |
| --- | --- | --- | --- |
| 0.500 (the guess) | 97.4% | 22.5% | 0.599 |
| 0.600 | 94.7% | 45.0% | 0.699 |
| 0.625 | 94.7% | 50.0% | 0.724 |
| **0.650** | **94.7%** | **57.5%** | **0.761** |
| 0.675 | 81.6% | 67.5% | 0.745 |
| 0.700 | 71.1% | 70.0% | 0.705 |

The curve has a shoulder at 0.65: below it, raising the floor blocks
unanswerable questions without costing answerable ones; above it, every step
costs several answerable questions for each unanswerable one it stops.

The guess was worse in the direction that matters least visibly: at 0.5 Gate 1
let through 77.5% of questions it should have stopped, every one of them
reaching the generator.

### Two of record 012's choices, measured

The same harness with one retriever disabled, and with the lexical query as a
conjunction (`scripts/retrieval-ablation.sh`):

| Configuration | hit@1 | hit@5 | hit@20 | MRR@20 |
| --- | --- | --- | --- | --- |
| Hybrid, lexical OR | 0.447 | 0.868 | 1.000 | 0.634 |
| Dense only | 0.368 | 0.763 | 0.974 | 0.542 |
| Lexical only | 0.237 | 0.737 | 0.921 | 0.441 |
| Hybrid, lexical AND | 0.368 | 0.763 | 0.974 | 0.542 |

Fusion beats either retriever alone on every metric, which is the claim records
001 and 003 made for the hybrid design. A conjunctive lexical query contributes
nothing: the AND row equals dense-only, because a natural Thai question
segments into more terms than any one 128-token child contains. The disjunction
stays.

## Alternatives considered

**Keep 0.5 and rely on Gate 2.** Gate 2 is real, but it runs after a model
call, and depends on the model declining to cite irrelevant passages — the
behaviour record 003 called "precisely the behaviour under suspicion".

**0.70, near the equal-error point.** Blocks 12.5 points more of the
must-abstain set and loses 23.6 points of answerable questions. The rule
prefers 0.65, and so would a reader who has to use the system.

## Consequences

- **Gate 1 alone stops 57.5% of questions it should.** The remaining 42.5% —
  mostly questions about real universities outside the corpus, and details
  adjacent to covered topics — reach the generator, and record 012 predicted
  exactly this. The end-to-end numbers in `evals/results/summary.md` show what
  Gate 2 and the prompt do with them.
- The floor is a property of this corpus and this embedding profile. A new
  document set or profile is a new sweep; the harness makes that one command.
- Two answerable questions now abstain at Gate 1. They are false abstentions,
  counted as such in the end-to-end results rather than hidden by the choice of
  metric.
