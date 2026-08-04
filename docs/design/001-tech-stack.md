# 001 — Storage, queue, and model stack

**Status:** Accepted · **Date:** 2026-08-04

## Context

Three choices set the shape of everything built after them: where vectors live,
how ingestion runs asynchronously, and which models the default configuration
reaches for.

The binding constraint is not throughput. It is that a reviewer with a laptop,
no GPU, and no API key must get from `git clone` to a working answer in under
five minutes. A demo that cannot be run is a screenshot.

## Decision

### Vectors live in Postgres, via pgvector

Dense vectors go in a `vector` column next to the chunk row. Lexical search
uses Postgres full-text search over the same table. Hybrid retrieval fuses the
two result sets with reciprocal rank fusion.

One database holds chunk text, metadata, access rules, dense vectors, and the
lexical index. A retrieved chunk and its permissions are consistent because
they were read in the same transaction, not because two systems were reconciled
afterwards.

Retrieval is written against a `VectorStore` protocol, not against pgvector
directly. A dedicated vector database earns its place at a corpus size this
project will not reach on a laptop; the protocol is there so that claim can be
tested later with a second backend and a benchmark, rather than asserted.

### Ingestion jobs run on arq

The API is async end to end. arq is async-native and speaks Redis, which is
already present for caching.

Celery is the better-known name and would screen better against a keyword
filter. It is also built around a synchronous worker model, so every task that
touches the async database layer needs an event loop bridged in by hand. That
bridge is a recurring source of subtle bugs — connections held across loops,
cancellation that does not propagate — and none of it teaches a reader anything
about this system. arq removes the whole category at the cost of a less
familiar name in the dependency list, which this record exists to explain.

### Models default to CPU and to local inference

- **Embedding:** a small multilingual model by default, with a larger,
  higher-quality profile selectable by configuration. Thai and English appear
  in the same corpus and often in the same document, so a multilingual model is
  a requirement, not a preference.
- **Reranking:** a cross-encoder, off by default and enabled by configuration.
  It is the single largest latency cost in the pipeline, and its value is a
  measurable claim — the evaluation harness reports the pipeline with and
  without it.
- **Generation:** a local model through Ollama by default. A hosted provider is
  reachable through the same interface for anyone who wants better answers.

Everything runs on CPU out of the box. The quality ceiling is lower than a
GPU-served stack, and the evaluation numbers are reported against the default
profile — the configuration a reader can actually reproduce.

## Alternatives considered

**A dedicated vector database from day one.** Better recall at scale and better
sparse-vector support. Adds a service to run, a second consistency boundary to
reason about, and a reconciliation job to write — all before a single
correctness problem in retrieval has been solved. Deferred behind the protocol,
not ruled out.

**FastAPI background tasks instead of a queue.** No infrastructure at all.
Ingestion of a large PDF takes minutes and must survive a restart, be
retryable, and report progress — none of which background tasks offer.

**Hosted embedding and generation APIs by default.** Better answers, less setup
code, and a hard dependency on an API key the reviewer does not have. Available
by configuration; not the default.

## Consequences

- One fewer service in `docker-compose.yml`, and hybrid retrieval is expressible
  as a single query rather than a fan-out and a merge.
- pgvector's index tuning is less mature than a dedicated store's. If recall
  degrades as the corpus grows, that shows up in the evaluation harness rather
  than in production, which is the point of building the harness early.
- arq's ecosystem is small. Anything the framework does not provide —
  scheduling, dead-lettering — is code this project owns.
- Reported quality numbers understate what the architecture can do on better
  hardware. Stated plainly in the evaluation write-up rather than quietly
  benchmarked on a GPU.
