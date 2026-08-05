# tamra

[![CI](https://github.com/fournarin/tamra/actions/workflows/ci.yml/badge.svg)](https://github.com/fournarin/tamra/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB)](./pyproject.toml)
[![Licence](https://img.shields.io/badge/licence-MIT-blue)](./LICENSE)

**Document Q&A that cites its sources — and abstains when it can't.**

> ⚠️ **Phase 0.** Skeleton, CI, and the first design records are in place. The
> retrieval pipeline lands in Phase 1. Nothing here answers a question yet.
> Progress is tracked in [Roadmap](#roadmap) and every phase is tagged.

---

## The problem

Retrieval-augmented generation is easy to demo and hard to trust. Wire a
retriever to a prompt to an LLM and you get fluent answers on the first try —
including for questions the documents never addressed.

The corpus here is Thai higher-education academic regulations, chosen because
it punishes every shortcut ([record 004](./docs/design/004-corpus-domain.md)).
Answers turn on clause numbers, where `ข้อ 21` and `ข้อ 22` are adjacent in
vector space and unrelated in meaning. Different universities answer the same
question differently, so an answer without a citation cannot be used at all.
And a wrong answer about whether a grade-point average clears the dismissal
threshold changes what someone does about their degree.

`tamra` treats that as the central engineering problem rather than a caveat in
the README:

- every claim in an answer is traced to a retrieved passage, and answers that
  cite nothing are rejected before a user sees them
- when retrieval finds no passage above the relevance floor, the system says so
  and shows what it searched, instead of generating something plausible
- **the refusal behaviour is measured**, not asserted — the evaluation suite
  includes questions the corpus cannot answer, and scores whether the system
  correctly declines

## Non-goals

Stated up front so they read as decisions rather than gaps: no GPU inference
path, no multi-tenancy, no agent framework, no Text-to-SQL. Each was considered
and cut — the reasoning lives in [`docs/design/`](./docs/design/).

## Architecture

```mermaid
flowchart LR
  Web["Next.js UI"] -->|"HTTP + SSE"| API["FastAPI"]
  API --> Retrieval["Retrieval<br/>dense + lexical → RRF → rerank"]
  API --> Ingest["Ingest API"]
  Ingest --> Worker["arq worker<br/>parse → chunk → embed"]
  Retrieval --> Gates["Evidence gates<br/>relevance floor · citation check"]
  Gates --> Gen["Grounded generation"]
  Retrieval --> PG[("PostgreSQL + pgvector<br/>chunks · vectors · FTS")]
  Worker --> PG
  Worker --> Redis[("Redis<br/>queue + cache")]
  Gen --> LLM["LLM<br/>Ollama or hosted"]
```

One database holds chunk text, metadata, dense vectors, and the lexical index,
so hybrid retrieval is a single query rather than a fan-out and a merge. The
reasoning — and what it costs — is in
[design record 001](./docs/design/001-tech-stack.md).

## Quick start

Requires Docker. No GPU, no API key.

```bash
git clone https://github.com/fournarin/tamra.git && cd tamra
docker compose up -d --build --wait
curl localhost:8000/readyz
```

The stack applies its own migrations — a one-shot `migrate` service that must
exit cleanly before the API starts — so `/readyz` answers `{"ready": true}`
rather than reporting a database with no schema in it.

CI runs exactly these commands on a clean machine every push, and asserts on
`/readyz` rather than on liveness, so the quickstart cannot silently rot into a
stack that boots without being able to answer.

<details>
<summary><strong>Running the API without Docker</strong></summary>

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
uvicorn tamra.main:app --reload --app-dir src
```

</details>

## Development

```bash
uv pip install -e ".[dev]"
pre-commit install

ruff check . && ruff format --check .   # lint
mypy                                     # types (strict)
pytest                                   # tests + coverage gate
```

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Skeleton, CI, design records | ✅ `v0.0.1` |
| 1 | Ingest → hybrid retrieval → cited answers, streaming UI | 🚧 |
| 2 | Evaluation harness, ablation study, CI quality gate | |
| 3 | Auth, observability, graceful degradation, blue-green reindex | |
| 4 | One deep dive — second vector backend + benchmark | |

## Design records

Decisions are recorded before the code that implements them, with the rejected
alternatives and their costs. Start at
[`docs/design/`](./docs/design/README.md).

## Provenance

This is a from-scratch rebuild of a production document-RAG system I designed
and built during an internship. That codebase and its documents belong to my
former employer and appear nowhere in this repository — no source, no
configuration, no corpus. What carried over is the engineering knowledge, which
is mine. The rules I work under are written down in
[design record 000](./docs/design/000-clean-room-protocol.md).

All demo documents are public or synthetic, and every one is accounted for in
[`data/corpus/SOURCES.md`](./data/corpus/SOURCES.md).

## Licence

MIT — see [LICENSE](./LICENSE).
