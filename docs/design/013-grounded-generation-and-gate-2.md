# 013 — Grounded generation and Gate 2

**Status:** Accepted · **Date:** 2026-12-05

## Context

[Record 003](./003-retrieval-and-grounding.md) decided what happens after
Gate 1: children expand to their parents, evidence is packed to a token budget
in fused order and numbered `[1] [2] …`, the model is told to mark every claim,
and **Gate 2 rejects any answer with no valid marker**. The README goes
further: answers that cite nothing are rejected *before a user sees them*.

Three things were left open, and the third collides with that README sentence:

1. What the generator is, behind what interface, and how one more dependency
   gets justified.
2. What the budget is counted in. [Record 008](./008-chunking.md) forbids
   reusing `chunks.token_count`, which is the embedding model's count, for the
   generator's budget.
3. How an answer can stream token by token and still be rejected before anyone
   reads it.

## Decision

### A `Generator` protocol, two HTTP implementations, one fake

`Generator.stream(system, prompt) -> AsyncIterator[str]`.

- **`OllamaGenerator`** — the default, per record 001. Ollama's native
  `/api/chat`, because the OpenAI-compatible endpoint cannot set `num_ctx`, and
  Ollama's default context is smaller than a packed prompt.
- **`OpenAICompatibleGenerator`** — `/chat/completions` with a base URL and an
  API key, which reaches every hosted provider and every self-hosted server that
  speaks that protocol. This is record 001's "hosted by configuration".
- **`FakeGenerator`** — scripted output for tests.

Both real ones are a streamed HTTP request. `httpx`, already in the dev
dependencies for the test client, moves to runtime dependencies; it is async,
streams, and cancels cleanly. A provider SDK would add a dependency per
provider for one endpoint each.

Temperature is 0. Answers are evaluated against exact expected values, and a
sampled answer would make the harness's numbers vary from run to run for
reasons unrelated to the change being measured.

### The budget is counted in UTF-8 bytes

The generator's tokenizer sits behind an HTTP API, so it cannot count. Bytes
can stand in for it safely: byte-level BPE and SentencePiece with byte fallback
— which covers the models this targets — never produce a token shorter than one
byte, so a byte count is an **upper bound** on the token count. A budget in
bytes can be too cautious; it cannot overflow.

That caution is expensive for Thai: three bytes per character means a budget of
12,000 bytes holds about 4,000 Thai characters. Defaults: 12,000 bytes of
evidence, at most 8 passages, `num_ctx` 8,192.

### Expansion and packing

Fused children map to their parents, deduplicated in fused order. A parent that
does not fit the remaining budget is replaced by the child that retrieved it,
rather than truncated: a truncated parent is the half-table record 002 warned
about, and the child is at least a whole unit. Each passage is numbered and
labelled with its document title and page, so the model can tell two
institutions' clauses apart by more than their content.

### The prompt asks for markers, or for an explicit refusal

The model answers in the question's language, ends every sentence with the
marker of the passage it came from, and replies exactly `NO_ANSWER` when the
passages do not contain the answer. `NO_ANSWER` has no markers, so it fails
Gate 2 by the same rule as any uncited answer; the report records that the
model declined rather than ignored the instruction, which is a different
failure to debug.

### Gate 2

1. Parse `[n]` and `[n, m]` out of the completed answer.
2. Drop every marker outside `1..N` — from the citation list **and from the
   text**, so the user never sees a citation chip that leads nowhere.
3. Zero valid markers → reject, outcome `abstained_no_citation`.

Surviving markers resolve to the numbered passage: document, page range, and
the character span that record 002 makes highlightable.

### Streaming holds the answer back until it has earned a citation

Gate 2's rule is "at least one valid marker". The moment the first valid marker
appears in the stream, the answer is certain to pass. Until then, it might not.

So the stream is **withheld until the first valid marker** and released from
then on. An answer that never cites anything is never shown — it is replaced by
an abstention, and the README's sentence holds under streaming rather than
being quietly traded for it. A well-behaved model cites in its first sentence,
so the delay is about one sentence. While the stream runs, a trailing fragment
that could still become a marker (`[`, `[1`) is held until it completes, so an
out-of-range marker is removed before it is sent, not after.

Each valid marker's resolved citation is sent as its own event the first time
it appears, so the client can render chips while the answer is still arriving.

### Timeouts and cancellation

Connect timeout 5 s, a read timeout between chunks, and a total deadline per
answer. A closed browser tab cancels the response task, which closes the
`httpx` stream, which closes the connection to the generator — Ollama stops
generating when its client goes away.

## Alternatives considered

**Stream immediately and retract on rejection.** The common approach. It shows
the user the exact text Gate 2 exists to suppress, then takes it back.

**No streaming.** Simple and honest, and a 3B model on CPU takes long enough to
answer that a blank screen reads as broken.

**Count with a local copy of the generator's tokenizer.** Exact, and couples
the API to the weights of whatever model the generator happens to serve, which
the protocol exists to keep out.

**Truncate parents to fit.** Fills the budget completely and hands the model
half a clause without telling it.

**Provider SDKs.** One dependency per provider, for a single streamed POST.

## Consequences

- A dependency is added: `httpx`, at runtime.
- The byte budget packs less Thai than the model could read. Measured cost is a
  question for the harness; the alternative cost is a silent overflow.
- An answer whose first marker arrives late streams late. That is the price of
  never showing an uncited answer, and it is paid only by answers that delay
  their evidence.
- `NO_ANSWER` is an English sentinel inside a Thai conversation, and a small
  model may paraphrase it. A paraphrase still has no markers and still fails
  Gate 2, so the failure is a less specific report, not a wrong answer.
