# Contributing

This is a single-maintainer project, so the process below is deliberately
short. It keeps only the practices that catch real mistakes — the rest would be
ceremony.

## Setup

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pre-commit install
docker compose up -d --wait
```

## The loop

```bash
git switch -c feat/short-slug
# write a failing test, then the code that passes it
gh pr create --fill
gh pr checks --watch
gh pr merge --squash --delete-branch
```

`main` is protected: no direct pushes, and CI must be green to merge.

## Design records come first

Anything that changes retrieval, generation, or the data model needs a record
in [`docs/design/`](./docs/design/README.md) **before** the code — context,
decision, rejected alternatives, and consequences.

If the record is hard to write, the design isn't ready. That is the point of
the rule, not a side effect of it.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/):
`feat` · `fix` · `perf` · `refactor` · `docs` · `test` · `chore`.

The subject says what changed. The body says **why** — the diff already covers
what. Commits that only a `git blame` reader will ever see are still worth
writing for that reader.

## Tests

```bash
pytest                 # unit + integration, with a 70% coverage floor
ruff check . && mypy   # lint and strict types
```

Test the paths where the system must **refuse** at least as hard as the paths
where it succeeds. Answering correctly with good sources is the easy half;
declining to answer when the corpus does not support one is the half this
project exists to get right, and the half that silently regresses.

Coverage is a floor, not a target. Do not write tests against getters to move
the number.

## Changes to retrieval or generation need numbers

No change to the retrieval or generation path is merged on the strength of a
few manual spot-checks. RAG is unusually good at feeling improved while getting
worse — five hand-picked questions look better, the other sixty-five in the
suite do not.

```bash
python -m tamra.eval --suite golden          # retrieval + Gate 1 sweep, no LLM required
python -m tamra.eval --suite golden --full   # adds generation, Gate 2, and abstention
bash scripts/retrieval-ablation.sh           # hybrid vs each retriever alone
```

Paste the before/after table into the pull request. If a metric drops, say why
it is an acceptable trade in the PR body. `evals/results/` is committed on
purpose, so quality changes appear in the diff and have to be approved
deliberately rather than drifting. The harness is described in
[record 016](./docs/design/016-evaluation-harness.md).

## Corpus documents

Every file added under `data/corpus/` must be public or synthetic, and listed
in [`data/corpus/SOURCES.md`](./data/corpus/SOURCES.md) with its origin and
licence. Run the audit before pushing:

```bash
bash scripts/pre-publish-check.sh
```

The reasoning is in
[design record 000](./docs/design/000-clean-room-protocol.md).

## Definition of done

- CI green
- Tests cover the success path and the refusal path
- Eval numbers in the PR body, if retrieval or generation changed
- Docs updated in the same PR, if user-visible behaviour changed
- No new `TODO` without an issue behind it
