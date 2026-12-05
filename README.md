# tamra

[![CI](https://github.com/fournarin/tamra/actions/workflows/ci.yml/badge.svg)](https://github.com/fournarin/tamra/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB)](./pyproject.toml)
[![Licence](https://img.shields.io/badge/licence-MIT-blue)](./LICENSE)

**Document Q&A over Thai academic regulations that cites its sources — and
abstains when it can't.**

Ask a question about a university's undergraduate regulations. tamra answers
only from retrieved passages, marks every sentence with the passage it came
from, and opens that passage with the cited span highlighted. When the corpus
does not support an answer, it says so, and shows what it searched for and what
came closest.

| A cited answer, source opened at the span | An abstention, shown as a result |
| --- | --- |
| ![Cited answer with the source panel open](./docs/img/answer.png) | ![Gate 1 abstention showing the searched terms and near misses](./docs/img/abstention.png) |

## The problem

Retrieval-augmented generation is easy to demo and hard to trust. Wire a
retriever to a prompt to an LLM and you get fluent answers on the first try —
including for questions the documents never addressed.

The corpus is Thai higher-education regulations, chosen because it punishes
every shortcut ([record 004](./docs/design/004-corpus-domain.md)). Answers turn
on clause numbers, where `ข้อ 21` and `ข้อ 22` sit next to each other in vector
space and mean different things. Different universities answer the same
question differently, so an answer without a citation is unusable. And a wrong
answer about a dismissal threshold changes what a student does.

That promise fails in two ways, and one check cannot catch both:

| Failure | Knowable | Defence |
| --- | --- | --- |
| Nothing relevant retrieved, the pipeline generates anyway | before the model call | **Gate 1** — an absolute relevance floor on cosine similarity |
| Something relevant retrieved, the model answers from its own parameters | only after | **Gate 2** — answers without a valid citation are rejected |

Gate 2 holds even while streaming: the answer is withheld until it cites a
passage it was given, so an uncited answer is never shown
([record 013](./docs/design/013-grounded-generation-and-gate-2.md)).

## Results

<!-- results:start -->
Measured 2026-12-05 on 3 synthetic regulations
(84 retrievable chunks), 38 answerable and 40
must-abstain questions, embedding `paraphrase-multilingual-MiniLM-L12-v2/384/fastembed-0.9.1`, generator
`ollama/qwen2.5:3b` on a laptop CPU, Gate 1 floor 0.65.

| Metric | Result |
| --- | --- |
| **Answer accuracy** — answerable questions answered with the expected value | **76.3%** (29/38) |
| **Citation correctness** — answered questions citing the expected clause | **91.4%** (32/35) |
| **Abstention rate** on must-abstain questions (higher is better) | **92.5%** (37/40) |
| False abstention on answerable questions (lower is better) | 7.9% (3/38) |
| Retrieval hit@5 / hit@20 / MRR@20 (no generator) | 0.868 / 1.000 / 0.597 |

Must-abstain questions answered anyway, by category: `{'adjacent_detail': 2, 'other_institution': 1}`.
Abstentions on must-abstain questions by gate: `{'gate_1': 23, 'gate_2': 14}`.
Full tables, per-category breakdown and the floor sweep:
[`evals/results/summary.md`](./evals/results/summary.md); retrieval ablation:
[`evals/results/ablation.md`](./evals/results/ablation.md).
<!-- results:end -->

Every figure above is written by `python scripts/readme-results.py` from files
that `python -m tamra.eval --suite golden --full` produces; rerun both to
reproduce them. What the figures do not show is under
[Limitations](#limitations).

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    Web["Static web app<br/>chat · upload · documents · login"]
  end
  Web -->|"HTTP + SSE"| API["FastAPI"]
  API -->|enqueue| Redis[("Redis<br/>arq queue · sessions")]
  Redis --> Worker["arq worker<br/>parse → chunk → embed → index"]
  Worker --> PG
  API --> Q["Query<br/>normalise · segment Thai"]
  Q --> Dense["Dense<br/>pgvector cosine, top 50"]
  Q --> Lex["Lexical<br/>Postgres FTS, top 50"]
  Dense --> RRF["RRF fusion → top 20"]
  Lex --> RRF
  RRF --> G1{"Gate 1<br/>best cosine ≥ floor?"}
  G1 -- no --> Abstain1["Abstain:<br/>what was searched, near misses"]
  G1 -- yes --> Pack["Parent expansion<br/>byte-budget packing"]
  Pack --> LLM["LLM<br/>Ollama or OpenAI-compatible"]
  LLM --> G2{"Gate 2<br/>valid [n] cited?"}
  G2 -- no --> Abstain2["Abstain"]
  G2 -- yes --> Answer["Answer + citations<br/>document · page · char span"]
  Dense --- PG[("PostgreSQL + pgvector<br/>chunks · vectors · tsvector")]
  Lex --- PG
```

One database holds chunk text, dense vectors and the lexical index, so a
retrieved passage and its document's state are read in one transaction
([record 001](./docs/design/001-tech-stack.md)). Thai has no spaces between
words and Postgres ships no Thai parser, so text is segmented with PyThaiNLP on
both sides, and clause references are indexed as composites (`ข้อ21`) beside
their parts ([005](./docs/design/005-thai-text-preprocessing.md),
[006](./docs/design/006-clause-composite-encoding.md)).

## Quick start

Requires Docker. No GPU, no API key.

```bash
git clone https://github.com/fournarin/tamra.git && cd tamra
docker compose up -d --build --wait
bash scripts/seed-corpus.sh          # ingests data/corpus/ through the API
open http://localhost:8000           # or visit it in a browser
```

That is enough for retrieval, Gate 1 and the whole UI. Answers need a generator.
The default is [Ollama](https://ollama.com) on the host, which the containers
reach at `host.docker.internal`:

```bash
ollama pull qwen2.5:3b               # about 1.9 GB, once
```

Any OpenAI-compatible server works too: set `TAMRA_LLM_PROVIDER=openai`,
`TAMRA_LLM_BASE_URL`, `TAMRA_LLM_MODEL` and `TAMRA_LLM_API_KEY` in `.env`.

The first ingest downloads the embedding model (about 220 MB) into a volume.
The compose file runs with `TAMRA_AUTH_REQUIRED=false`, so requests are
attributed to a demo user; set it to `true` to use the login page. The app
refuses to start with auth off when `TAMRA_ENVIRONMENT=production`.

<details>
<summary><strong>API by hand</strong></summary>

```bash
curl -s -X POST localhost:8000/api/v1/chat/sessions -H 'Content-Type: application/json' -d '{}'
curl -s -X POST localhost:8000/api/v1/chat/sessions/<id>/ask \
  -H 'Content-Type: application/json' \
  -d '{"question": "มหาวิทยาลัยศิลาทองเก็บค่าปรับลงทะเบียนล่าช้าวันละเท่าไร"}'
# Add -H 'Accept: text/event-stream' to stream the same turn.
```

Interactive docs at `http://localhost:8000/docs`.
</details>

## Development

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
docker compose up -d --build --wait            # Postgres on :5433, Redis on :6380

ruff check . && ruff format --check .
mypy                                           # strict
pytest                                         # TAMRA_TEST_REAL_MODEL=1 adds the real-model tests

python -m tamra.eval --suite golden            # retrieval + Gate 1 sweep, no LLM
python -m tamra.eval --suite golden --full     # end to end, needs the LLM
bash scripts/retrieval-ablation.sh             # hybrid vs each retriever alone
python scripts/readme-results.py               # copy results into this README
```

CI runs lint, strict types and the full suite — including the real-model tests,
against a cached model — type-checks the web app, and boots the compose stack
on a clean machine, asserting `/readyz` and the served UI.

## Limitations

Stated as plainly as the results, because they are part of them.

- **The corpus is synthetic and small.** Three documents written for this
  project, about 80 clauses ([record 010](./docs/design/010-synthetic-corpus.md)).
  The questions were written by the same author, so vocabulary overlap between
  question and passage is higher than real users would produce, which flatters
  both retrievers. Real §7 regulations are admissible and are the next step.
- **Gate 1 cannot recognise a question about a university outside the
  corpus.** A question about a real university's minimum credit load is close
  in meaning to the same clause at a fictional one, and cosine says so. Those
  questions reach the generator and depend on the prompt and Gate 2
  ([record 012](./docs/design/012-hybrid-retrieval-and-gate-1.md)).
- **Fusion can bury a lone exact clause match.** For a bare `ข้อ 28`, lexical
  search ranks the clause first, dense search never finds it, and RRF with
  k = 60 ranks it fifth or lower, behind chunks both retrievers half-agree on. Changing k needs a sweep; the harness exists to run it.
- **Retrieval metrics move between ingests by a few points.** Lexical ties are
  broken by chunk id, a random UUID assigned at ingest, so the same corpus
  re-ingested gave hybrid hit@1 of 0.395, 0.421 and 0.447 in three runs.
  hit@20 (1.000) and every Gate 1 figure use cosine and did not move; the
  conclusions of [record 017](./docs/design/017-gate-1-floor-calibrated.md)
  held in every run. A deterministic tie-break is a retrieval change and will
  come with its own numbers.
- **String scoring under-counts correct answers.** Answers are accepted if they
  contain an expected value; a correct answer phrased unusually is scored wrong.
  The accuracy figure is a floor ([record 016](./docs/design/016-evaluation-harness.md)).
- **The default models are the weakest reproducible ones.** A 384-dimension
  multilingual MiniLM for embeddings and a 3B model for generation, both on CPU
  ([records 009](./docs/design/009-embedding-profile.md),
  [013](./docs/design/013-grounded-generation-and-gate-2.md)). Answers take tens
  of seconds on a laptop.
- **One question at a time.** Follow-ups are not rewritten with earlier turns
  ([record 014](./docs/design/014-chat-and-authentication.md)).
- **Not built:** the cross-encoder reranker record 003 described, OCR, roles and
  per-document permissions, and a second vector backend.

## Design records

Every decision about retrieval, generation and the data model was written down
before the code, with the alternatives rejected and what each choice costs.
Eighteen records, starting at [`docs/design/`](./docs/design/README.md).
Read 003 and 012 first.

## Provenance

This is a from-scratch rebuild of a production document-RAG system I designed
and built during an internship. That codebase and its documents belong to my
former employer and appear nowhere in this repository — no source, no
configuration, no corpus. What carried over is the engineering knowledge. The
rules are in [record 000](./docs/design/000-clean-room-protocol.md); every
corpus file is accounted for in [`data/corpus/SOURCES.md`](./data/corpus/SOURCES.md).

## Licence

MIT — see [LICENSE](./LICENSE). Changes are listed in [CHANGELOG.md](./CHANGELOG.md).
