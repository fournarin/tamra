# 010 — The v1 corpus is synthetic

**Status:** Accepted · **Date:** 2026-12-05

## Context

[Record 004](./004-corpus-domain.md) chose the domain: Thai higher-education
academic regulations, from several institutions, so that the same question has
different correct answers depending on which university it is about. It named
two admissible sources — regulations of Thai state agencies, outside copyright
under §7, and documents written for this project — and `SOURCES.md` admits
both.

It did not decide which of the two the first release is built on, and the
choice decides what the evaluation harness can claim.

An evaluation set is a list of questions with known answers. For a real
regulation, "known" means a person has read the official text, confirmed the
file in the repository is the version that was in force on a stated date,
confirmed the extracted text matches the printed one, and written the expected
answer from it. That is a per-document review, and it is the review that makes
a §7 document admissible under record 000's rule 4 in practice rather than in
principle. This release does not include it.

## Decision

**v1 ships three synthetic undergraduate academic regulations, for three
fictional public universities, written for this project.**

- `ธาราวดี` (Tharawadi), `ศิลาทอง` (Silathong), and `วนาลัย` (Wanalai). The
  names were chosen to be institution-shaped and to name no real university.
- Each file opens with a line saying, in Thai and English, that it is synthetic
  and governs no one — record 000 requires that no reader can mistake it for a
  regulation in force.
- Markdown, which the parser in [record 007](./007-parsing-and-the-text-artifact.md)
  already accepts. The chunker's heading rules in
  [record 008](./008-chunking.md) see the same `หมวด` / `ข้อ` structure a
  published regulation has.
- The three are built as **deliberate near-duplicates**. They cover the same
  topics — registration load, late registration, withdrawal, grading,
  probation and dismissal, leave of absence, graduation — with different
  numbers, and the clause numbering is offset between institutions, so that
  "the minimum load" is `ข้อ 12` in one, `ข้อ 15` in another and `ข้อ 10` in
  the third. That is the property record 004 chose the domain for, set up so
  the harness can measure it instead of hoping a real corpus happens to show
  it.
- Each document also covers something the others do not, so that a question
  can be answerable at one institution and not at another.

Real §7 regulations remain admissible and are the intended next step: the
pipeline does not know or care which kind it ingests, and a document added
later goes through `SOURCES.md` like any other.

## Alternatives considered

**Real regulations from day one.** The better demonstration, and the one
record 004 had in mind. Rejected for this release because each one needs the
human review described above before its expected answers can be trusted; an
evaluation set written against text nobody checked would turn the harness's
numbers into assertions.

**A mix — one real regulation and two synthetic.** Looks more credible and
measures less: the near-duplicate structure only exists if the documents were
written to share topics, and a real document would not share clause offsets
with the synthetic ones by design.

**One synthetic document.** Smaller, faster to write, and it removes the
cross-institution failure — a fluent, cited, wrong-university answer — which
record 004 named as the hardest problem in the domain.

## Consequences

- **Every number in the README is measured on text written by the same person
  who wrote the questions.** Vocabulary overlap between question and passage is
  higher than real users would produce, which flatters both retrievers. The
  README states this beside the results table, not in a footnote.
- The corpus is small, around a hundred clauses. Record 004 already warned that
  small corpora make retrieval look better than it is; that applies with more
  force here.
- The expected answers are exact by construction, which is what lets the
  harness score answers deterministically (record 016) instead of asking a
  model to judge them.
- Adding a real regulation is a documented operation, and the evaluation set
  gains questions for it in the same pull request.
