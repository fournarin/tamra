# 011 — The ingestion worker and the document API

**Status:** Accepted · **Date:** 2026-12-05

## Context

[Record 002](./002-data-model-and-ingestion.md) fixed the shape of ingestion: a
state machine `pending → parsing → chunking → embedding → indexing → ready`,
each transition committed before the next stage starts, errors classified as
`transient` or `permanent`, and the job row as the only source of truth for
progress. [Record 001](./001-tech-stack.md) put it on arq.

What neither decided is what a stage *persists*, because that is what "resume"
means. A worker that dies during embedding and restarts has to know which
vectors are already written, and the answer has to come from the database, not
from the dead process's memory. The upload API's shape was also left open, and
one of its requirements — reject by declared type and size *before* reading the
body — constrains it more than it looks.

## Decision

### Each stage leaves the database in a state the next attempt can start from

| Stage | Writes, then commits | Re-running it after a crash |
| --- | --- | --- |
| parsing | text artifact to storage, `text_storage_key`, `page_count`, `parser_version` | skipped if `text_storage_key` is set |
| chunking | every parent and child row, with `lexeme_source`, **no** vectors | deletes the document's chunks and rewrites them, in the same transaction |
| embedding | vectors in batches of 32, one commit per batch, progress = embedded / total | embeds only children whose `embedding IS NULL` |
| indexing | `documents.status = ready`, profile and segmenter versions, job `ready` | one transaction; refuses if any child lacks a vector |

Embedding is the only long stage, so it is the only one that commits partway.
Everything else is short enough that redoing it is cheaper than reasoning about
a half-finished version of it.

### A document is retrievable only once it is `ready`

Retrieval filters on `documents.status = 'ready'`. Chunks exist from the
chunking stage onwards, and their vectors arrive over minutes; a query issued
in between would otherwise see half a document, retrieve from the half that
happened to be embedded, and cite it as if it were the whole.

### One job runs once at a time, enforced by Postgres, not by the queue

arq re-runs a job whose worker died, and on startup the worker re-enqueues
every job not in a terminal state, so a crash before arq noticed is recovered
too. Either path can deliver the same job twice. The job therefore takes a
session-level `pg_try_advisory_lock` on its id for its whole run and returns
immediately if another worker holds it. The lock is tied to the connection, so
a worker killed outright releases it with its socket — no lease to expire, no
stale lock to clean up.

### Errors are classified by type, and an unknown error is permanent

- `transient`: storage errors, database connection and timeout errors,
  `OSError`, `TimeoutError`. Retried with backoff `min(2^attempt, 60)` seconds,
  up to five attempts, then failed as `transient` with the last reason.
- `permanent`: every parser error from record 007 (unsupported type, encrypted,
  unreadable, no extractable text) and a dimension mismatch from record 009.
  Failed on first sight with the reason in `error_detail`.
- Anything else is **permanent**, with the exception type in the detail. An
  unclassified exception is a bug, and retrying a bug five times is the
  ninety-second error message record 002 set out to avoid.

### Upload is a raw body, not multipart

`POST /api/v1/documents` takes the file as the request body:
`Content-Type` is the file's type, `X-Filename` carries the name, and an
optional `Idempotency-Key` header names the job.

The requirement that decides it: reject by declared type and size before
reading the body. With a raw body both are headers — `Content-Type` and
`Content-Length` — and a 415 or 413 goes back before a byte of the file is
read. With multipart, the type belongs to a part inside the body, so it cannot
be checked without reading into it. The body is then read with a hard cap, so a
client that lies about `Content-Length` or omits it is still cut off at the
limit.

Byte-identical uploads return the existing document (200, not 201). An upload
of a document whose ingestion failed starts a new job for it, since the
failure may have been transient or the parser may have been fixed since.

### Progress streams over SSE by polling the job row

`GET /api/v1/jobs/{id}/events` reads the job row every half second and sends an
event when `state`, `stage` or `progress` changed, ending at a terminal state.

Redis pub/sub would push updates without polling, and it would make a message
channel the thing the client listens to while the job row stays the thing that
is true. A dropped message would then be a progress bar that stops moving on a
job that finished. Polling one row by primary key twice a second per open
stream costs nothing at this scale and cannot disagree with the row.

### Other endpoints

`GET /api/v1/documents` (paginated, with status), `GET /api/v1/documents/{id}`,
`GET /api/v1/documents/{id}/text` (the record-007 artifact, for citation
resolution), `GET /api/v1/jobs/{id}`.

## Alternatives considered

**arq's own retry counter for everything.** Simpler, and it retries a corrupt
PDF exactly as often as an unreachable database.

**Embed everything in memory and write it in one transaction at the end.** One
commit instead of dozens, and a crash at 95% loses all of it — the case the
state machine exists for.

**A lease column with an expiry instead of an advisory lock.** Works across
connection poolers that break session locks. Needs a timeout that is either too
short for a large PDF or too long for recovery, and a sweeper; the advisory lock
needs neither at this deployment's size.

**Multipart upload.** The conventional choice and what browsers' form posts
produce. Loses the pre-read type check, and adds a parsing dependency
(`python-multipart`) for one endpoint.

## Consequences

- Ingestion costs one commit per 32 children. At minutes per document this is
  noise.
- A connection pooler in transaction mode would break the advisory lock. None
  is in the stack; if one is added, this record is the one to revisit.
- An upload client has to set headers rather than post a form. The web app does
  this in a dozen lines; `curl --data-binary` does it in one.
- The SSE stream holds a database round trip every half second for as long as a
  progress page is open.
