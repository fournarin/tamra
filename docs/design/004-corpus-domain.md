# 004 — Corpus domain

**Status:** Accepted · **Date:** 2026-08-04

## Context

Records 002 and 003 were written with a machinery-maintenance corpus in mind —
manuals, procedures, datasheets. That was inherited thinking rather than a
decision: it is the domain I happened to know, and no record ever justified it.

Two problems with leaving it unexamined. It is the domain of the system this
project was written clean-room to avoid resembling
([record 000](./000-clean-room-protocol.md)) — the code is mine and the
architecture is general knowledge, but choosing the same corpus invites a
question that costs more to answer than to avoid. And the corpus was never
sourceable: manufacturer manuals are copyrighted, so rule 4 of record 000 would
have excluded almost every realistic document.

A corpus has to satisfy four things or it wastes work already done:

1. **Genuinely redistributable**, not merely available
2. **Exact identifiers that carry meaning** — without them hybrid retrieval has
   no argument for existing and the lexical half is decoration
3. **Abstention has to matter** — a domain where being wrong is free cannot
   demonstrate the thesis
4. **Thai** — the segmentation work in record 002 is real engineering, and an
   English-only corpus discards it

## Decision

**Thai higher-education academic regulations.**

Ministry regulations and announcements (อว.), and the undergraduate academic
regulations (ข้อบังคับว่าด้วยการศึกษาระดับปริญญาตรี) published by several
public universities.

### Why this corpus

**The licence question has a statutory answer.** Thai Copyright Act §7(1)–(2)
places laws, regulations, announcements, and orders of state agencies outside
copyright entirely. Public universities are state agencies, so their
ข้อบังคับ and ประกาศ fall under the same provision. This is not permissive
licensing that could be revoked — it is material that copyright never attached
to. Every file still records its §7 basis in `SOURCES.md`.

**The identifiers are the point of the document.** A regulation is a numbered
structure: `ข้อ 21`, `หมวด 4`, `ข้อ 21 วรรคสอง`. An embedding places `ข้อ 21`
and `ข้อ 22` at effectively the same point in vector space — they differ by one
character and mean entirely different things. Retrieval that cannot distinguish
them is retrieval that cites the wrong rule confidently. This is the case the
lexical half exists for, and it is native to the domain rather than a contrived
demonstration.

**Multiple institutions make citations load-bearing.** The same question —
"หน่วยกิตขั้นต่ำต่อภาคการศึกษาคือเท่าไร" — has different correct answers at
different universities. An answer without a citation is not merely unverified,
it is unusable, because the reader cannot tell which institution it describes.
Most RAG demos cite because citing looks rigorous. Here the answer means
nothing without one.

It also supplies a clean class of unanswerable questions for the evaluation
suite: a question about an institution outside the corpus is *answerable in
principle and unanswerable from these documents* — precisely the case a
retrieve-then-generate pipeline fails on, because the retriever will happily
return a confident near-match from a different university.

**The stakes are real and legible.** Whether a student is dismissed for a
grade-point average below a threshold, how many credits graduation requires,
whether a late registration is permitted — a wrong answer here changes what
someone does about their degree. Every reader has been a student, so no domain
briefing is needed to see why abstaining beats guessing.

**It is Thai throughout.** Regulations are written in dense Thai compounds —
`การลงทะเบียนเรียนล่าช้า`, `ระดับคะแนนเฉลี่ยสะสม` — with no inter-word spaces.
The segmentation problem in record 002 is not a curiosity here; nothing works
without it.

### What this changes

Nothing structural. The schema, the two gates, and the retrieval design in 002
and 003 are domain-independent, which is the test of whether they were designed
or merely fitted. Examples in those records and in the test fixtures are
updated to match; the decisions they record stand unchanged.

## Alternatives considered

**Machinery maintenance, as originally assumed.** Rejected on sourcing before
anything else: manufacturer manuals are copyrighted and rule 4 admits neither
them nor a synthesised substitute pretending to be them. The resemblance to the
prior system is a second, independent reason.

**Open-source software documentation.** The safest licences and the most
legible corpus to an international reader, with excellent identifiers —
`ERROR 23505`, `pg_stat_activity`. Discards the Thai work entirely, and
"chat with the docs" is the most crowded genre in this space; the project would
be judged against dozens of near-identical repositories.

**Thai labour law.** Nearly as good — same §7 basis, same identifier structure,
higher stakes. Education wins on the multi-institution property: labour law has
one authoritative text, so citations verify an answer but are not required to
interpret it.

**Thai public-health guidance.** The strongest case for abstention of any
option considered. Rejected on two counts: licensing is per-publication rather
than statutory, and a document-grounded medical answering system invites being
read as clinical advice — a framing problem that has nothing to do with the
engineering being demonstrated.

**Aviation regulation (FAA).** Public domain, superb identifiers, high stakes,
and no Thai. Strictly dominated by the education corpus once Thai is a
requirement.

## Consequences

- The corpus is small, and small corpora make retrieval look better than it is:
  recall@10 over a few hundred documents is not evidence of much. The
  evaluation write-up states the corpus size next to every number.
- Regulations are amended. A corpus captured on a date goes stale, and a
  confidently cited superseded rule is exactly the failure this project claims
  to prevent. Each document records its effective date, and questions whose
  answer depends on the version are a category in the golden set rather than
  something to hope does not come up.
- Near-duplicate documents across institutions are hard for retrieval in a way
  a single manual set is not — a wrong-university answer is fluent, plausible,
  cited, and wrong. This is a harder problem than the one the domain replaced,
  chosen deliberately.
- Regulations are already well structured, so parsing is easier than it would
  be for scanned manuals. That removes an OCR problem this project was not
  going to solve well anyway, and moves the difficulty to retrieval, where the
  interesting decisions are.
