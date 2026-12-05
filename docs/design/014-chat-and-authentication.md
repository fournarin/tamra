# 014 — Chat sessions and authentication

**Status:** Accepted · **Date:** 2026-12-05

## Context

[Record 002](./002-data-model-and-ingestion.md) created `users`,
`chat_sessions`, `messages` and `message_citations`; `messages.outcome` records
which gate a turn ended at, and `retrieval_report` carries why. What remains is
the API over them, and the identity that `uploaded_by`, `chat_sessions.user_id`
and `audit_log.actor_id` point at.

Issue #19 sketched authentication as argon2 hashing and short-lived JWTs with
refresh. Both would be new dependencies, and the rule for those is a record.
Writing the record changed the answer.

## Decision

### Chat

- `POST /api/v1/chat/sessions`, `GET /api/v1/chat/sessions`,
  `GET /api/v1/chat/sessions/{id}` (with messages and citations).
- `POST /api/v1/chat/sessions/{id}/ask` returns the whole turn as JSON, or
  streams it as server-sent events when the request sends
  `Accept: text/event-stream`. One route, two representations of the same turn.
- Both messages are persisted: the user's question, and the assistant's turn
  with its outcome, its retrieval report and its resolved citations. A turn
  that fails for an infrastructure reason — the generator is unreachable — is
  reported to the client and not persisted as an assistant message, because the
  three outcomes in `messages.outcome` are statements about evidence, and "the
  model server was down" is not one.

**Each question is retrieved on its own.** Earlier turns are not folded into
the query or the prompt. Record 003 excludes query rewriting from Phase 1, and
a follow-up like "what about at Silathong?" needs exactly that to be answered
well. The session is a transcript, not a context window.

### Passwords: scrypt from the standard library

`hashlib.scrypt` with `n = 2^14, r = 8, p = 1`, a 16-byte random salt, and the
parameters stored in the hash string so they can be raised later without
invalidating existing hashes. Comparison is `hmac.compare_digest`.

scrypt is memory-hard, which is the property argon2 is chosen for, and it is in
the standard library. argon2id is the better function on paper and a compiled
dependency in practice; at a single-maintainer demo's threat model, the
difference does not pay for the dependency.

### Sessions: opaque tokens in Redis

Login returns a random 32-byte token. Redis holds
`session:<sha256(token)> → user id` with a twelve-hour expiry. The browser gets
it as an `HttpOnly`, `SameSite=Strict` cookie (`Secure` in production); API
clients send it as `Authorization: Bearer`. Logout deletes the key.

JWTs were rejected. Their advantage is verification without server state, and
this system has server state already — Redis is in the stack for the queue. In
exchange they bring a signing secret to manage, and revocation that needs
either a deny-list (server state again) or tokens short enough to need a
refresh flow, which is a second token type and its rotation logic. An opaque
token is revoked by deleting one key. Only its hash is stored, so a Redis dump
does not hand out live sessions.

`SameSite=Strict` is the CSRF defence. A cross-site form cannot send the cookie
at all, and no state-changing route accepts a request a form could build
without it.

### `AUTH_REQUIRED=false` for demos, refused in production

With `TAMRA_AUTH_REQUIRED=false`, unauthenticated requests are attributed to a
local demo user created on first use, so uploads and chat still have an owner.
The application refuses to start with that setting when
`TAMRA_ENVIRONMENT=production` — a guard in startup, not a warning in a log.

The default is `true`. The quickstart's `docker-compose.yml` sets it to `false`
explicitly, so the open setting is visible where it is used.

## Alternatives considered

**argon2id via `argon2-cffi`.** The OWASP first choice. A compiled dependency
for a margin that does not matter here.

**JWT with refresh, as the issue proposed.** Stateless verification the system
does not need, paid for with a secret, a refresh flow, and revocation that is
harder than deleting a key.

**Server-side sessions in Postgres.** Works, and adds a table and a cleanup job
for expiry that Redis does natively.

**Multi-turn context in the prompt.** Better follow-ups, and an unmeasured
change to what Gate 1 and Gate 2 see. Waits for the harness to have
conversational cases.

## Consequences

- No new dependency.
- A Redis flush logs everyone out. Acceptable for this deployment; a reason to
  revisit if sessions ever need to survive one.
- Follow-up questions that depend on the previous turn will often abstain or
  answer about the wrong institution. That is visible, and safer than the
  alternative.
- Roles, per-document permissions and OAuth remain Phase 3, as issue #19 said.
