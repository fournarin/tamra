# 000 — Clean-room protocol

**Status:** Accepted · **Date:** 2026-08-04

## Context

I designed and built a production document-RAG system during an internship. My
employer owns that codebase and the documents it was fed. My employment
agreement grants me the right to rebuild a similar system from scratch for my
own portfolio, and to describe myself as its author — but explicitly not to
copy that source verbatim, and not to use any of the employer's data.

Those are two different obligations and only one of them is about code. The
retrieval architecture, the evaluation methodology, and the reasons behind each
trade-off are general professional knowledge and travel with me. The
implementation and the corpus do not.

The risk is not deliberate copying. It is that a rebuild done with the original
open in the next window drifts into transcription without anyone intending it.

## Decision

This repository is written clean-room, under five rules:

1. **Fresh history.** New repository, no clone, no file copied in from the
   original, no commit imported.
2. **Record before code.** Every non-trivial module gets a design record in
   this directory, written in my own words from my own understanding, before
   implementation starts. The implementation is written against the record.
3. **No side-by-side.** The original is not open while the corresponding module
   is being written here. Anything I remember well enough to write from memory
   is know-how; anything I would need to look up, I redesign.
4. **Public corpus only.** Demo documents are either published publicly or
   synthesised by me. Every file in `data/corpus/` is listed in
   `data/corpus/SOURCES.md` with its origin and licence. No document, machine
   name, configuration value, or screenshot from the original deployment
   appears anywhere in this repository.
5. **No borrowed credibility.** The README may state that this rebuilds a
   system I built professionally. It does not name the employer as an endorser,
   use their marks, or reproduce any internal document.

## Alternatives considered

**Fork the original and strip it down.** Fastest path to a working demo, and
categorically not available — it would be the verbatim copying the agreement
rules out, regardless of how much was later deleted.

**Rebuild with the original open as a reference.** Tempting, and the failure
mode is silent: line-by-line similarity accumulates without a decision ever
being made to copy. Rule 3 exists because good intentions do not survive a
long debugging session.

**Build something unrelated instead.** Avoids the question entirely, and throws
away the actual asset — two months of hard-won knowledge about why grounded
retrieval fails in practice. The agreement grants this right specifically; not
using it would be the wrong lesson to draw.

## Consequences

- Slower. Modules get designed twice — once professionally, once here.
- Better artifact. The design records exist because of a legal constraint, but
  they are the part of this repository a reviewer learns the most from.
- The corpus cannot be the original's, and rule 4 rules out most of what could
  have replaced it directly. That constraint drove the domain choice in
  [record 004](./004-corpus-domain.md), which turned out to be the better
  problem — near-duplicate regulations across institutions are harder to
  retrieve over than one curated internal set.
- Some capabilities are simply out of reach here and are not attempted. They
  are listed as non-goals in the README rather than left as implied gaps.
