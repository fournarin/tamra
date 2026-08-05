# tamra — working notes for Claude Code

Document Q&A over Thai higher-education academic regulations that cites its
sources and abstains when it cannot. Portfolio project, single maintainer.

**Read [`docs/design/`](./docs/design/README.md) before proposing anything.**
Five records; they carry the reasoning this file only summarises.

## Non-negotiables

**Record before code.** Anything touching retrieval, generation, or the data
model gets a numbered record in `docs/design/` first — context, decision,
rejected alternatives, consequences. If the record is hard to write, the design
isn't ready. Records are never edited to change a decision; a decision that
turns out wrong gets a new record that supersedes it.

**Clean-room.** This is a from-scratch rebuild of a production system the author
built during an internship; that employer owns the original. No source, config,
document, or identifier from it appears here — see
[record 000](./docs/design/000-clean-room-protocol.md). Never suggest copying
from another codebase. Corpus files are public-domain Thai state-agency
regulations (Copyright Act §7) or synthetic, and every one is listed in
`data/corpus/SOURCES.md` before it is added.

**No retrieval change without numbers.** RAG is unusually good at feeling
improved while getting worse. Changes to retrieval or generation need
before/after eval figures in the PR — never a handful of spot-checks. The
harness lands in Phase 2; until then, say so rather than claiming a change is
an improvement.

**Test the refusal path at least as hard as the answer path.** Answering
correctly with good sources is the easy half. Declining when the corpus does
not support an answer is the half this project exists for, and the half that
regresses silently.

## The thesis, in one table

The promise fails two ways, and one check cannot catch both:

| Failure | Knowable | Defence |
| --- | --- | --- |
| Nothing relevant retrieved, pipeline generates anyway | before the model call | Gate 1 — absolute relevance floor |
| Something relevant retrieved, model answered from its own parameters | only after | Gate 2 — citation enforcement |

## Commands

```bash
docker compose up -d --build --wait  # Postgres+pgvector on :5433, Redis on :6380
                                      # `migrate` applies the schema before the API starts;
                                      # without --build you get whichever image you built last
uv pip install -e ".[dev]"
pytest                                # needs the database up
ruff check . && ruff format --check .
mypy                                  # strict
alembic upgrade head
bash scripts/pre-publish-check.sh     # before any push that touches data/corpus/
```

## Workflow

`main` is protected: no direct pushes, CI must be green. Branch → failing test →
code → `gh pr create --fill` → read your own diff in the GitHub UI → squash
merge. Conventional Commits; the body says *why*, the diff already says what.

Full detail in `.notes/WORKFLOW.md` (gitignored, local only).

## Things that already bit, so they don't bite twice

- **Compose publishes 5433/6380, not 5432/6379.** A locally installed Postgres
  binds `127.0.0.1:5432` specifically, which beats Docker's `*:5432`, and the
  resulting `role "tamra" does not exist` reads like a credentials problem.
- **`.gitignore` patterns are anchored (`/models/`).** Unanchored, `models/`
  also matched `src/tamra/db/models/` and kept the whole ORM package out of the
  repository while it sat happily in the working tree. `tests/test_packaging.py`
  guards this now.
- **`known-first-party` is declared, not inferred.** Ruff's inference disagreed
  between an editable local install and CI's built one, on the same version.
- **CI installs into a venv**, not `--system` — the runner's Python is
  externally managed (PEP 668).
- **Alembic autogenerate does not emit `CREATE EXTENSION`.** The `vector`
  extension line in `alembic/versions/0001_*.py` is hand-written and a later
  regeneration will drop it.
- **`docker compose up -d` does not rebuild.** A stale image serves old code
  while the working tree looks current. The symptom was `/readyz` returning
  `{"ready": true, "checks": {}}` — a response shape the source had not
  contained for a day. Quickstart, CI, and the command above all pass `--build`.
- **Nothing applies migrations unless something is told to.** The container path
  had no `alembic upgrade head` in it at all, so `docker compose up --wait`
  reported a healthy stack whose `/readyz` was 503 forever. The `migrate`
  service owns this now, and CI asserts `"ready":true` rather than liveness.

## Current state

Phase 1 (ingest → hybrid retrieval → cited answers). Issue #6 done: schema,
migrations, real readiness probe. Next by dependency: #7 Thai preprocessing,
#8 storage protocol. Phase plan in `.notes/REBUILD_PLAN.md`.
