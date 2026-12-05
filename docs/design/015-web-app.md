# 015 — The web app has no build step

**Status:** Accepted · **Date:** 2026-12-05

## Context

Issue #20 asks for four routes — chat, upload, documents, login — and names the
one interaction that matters: **a citation chip opens the source document at
the right page with the cited span highlighted.** Abstentions render as a
result, not as an error. The README's architecture diagram drew a Next.js
front end; no record ever chose one.

[Record 001](./001-tech-stack.md)'s constraint applies to the front end as much
as to the models: `git clone` to a working answer in five minutes, on a laptop,
with one command.

## Decision

**A static single-page app — HTML, CSS and ES modules — served by the API at
`/`, with no build step and no Node in the runtime image.**

- Four hash routes: `#/chat`, `#/upload`, `#/documents`, `#/login`.
- Plain DOM code with JSDoc types, checked by the TypeScript compiler with
  `checkJs` in a third CI job. TypeScript is a CI tool here, run through `npx`
  at a pinned version, not a build step: the files that are type-checked are
  the files that are served.
- Streaming uses `fetch` and a reader over the response body, because
  `EventSource` cannot send a POST body.
- The citation viewer fetches the record-007 artifact, renders the cited page
  from the artifact's page map, wraps `[char_start, char_end)` in a `<mark>`,
  and scrolls it into view. The span is the stored one; nothing on the client
  searches for the text.
- Model output is inserted as text, never as HTML.

## Alternatives considered

**Next.js, as the README drew it.** The expected choice for a portfolio
project. It brings a Node toolchain, a second container or a multi-stage image,
a dependency tree an order of magnitude larger than the Python one, and server
rendering for four routes behind a login. None of that demonstrates anything
about grounded retrieval, and all of it sits on the five-minute path.

**A bundler without a framework (Vite).** Smaller, and still a build step and a
`node_modules` between a clone and a running app.

**Server-rendered templates.** No JavaScript to type-check, and streaming
tokens into a page still needs JavaScript; the result is two rendering models
instead of one.

## Consequences

- The UI is deliberately plain. Polish goes into the citation viewer and the
  abstention panel, the two screens issue #20 names, and nowhere else.
- No component library, no client-side state library. If the app grows past
  four routes this record should be revisited, not stretched.
- The type check covers only what JSDoc annotates. It is weaker than
  TypeScript sources and much stronger than nothing.
- The README's diagram changes to match.
