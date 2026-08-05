# 006 — Clause composite encoding

**Status:** Accepted · **Date:** 2026-08-05
**Supersedes:** the composite notation in
[record 005](./005-thai-text-preprocessing.md). Everything else in 005 stands.

## Context

Record 005 decided that a clause reference is indexed as a composite token
*and* as its parts, so that hybrid retrieval can later choose between precision
and recall without a re-ingest. It wrote that composite as `ข้อ_21`.

The notation was never measured. It does not survive Postgres.

`lexeme_source` is fed to `to_tsvector` under the `simple` configuration, whose
parser treats `_` as a separator. Measured against the running database:

```
to_tsvector('simple', 'ข้อ_21 ข้อ 21')   →   '21':2,4 'ข้อ':1,3
to_tsvector('simple', 'ข้อ 21')          →   '21':2   'ข้อ':1
```

The composite decomposes into exactly the two lexemes the parts already
contribute. It adds two positions and no lexeme. Record 005's decision — make
the choice available in the index — would not have been implemented by record
005's notation, and nothing would have failed: ingestion would succeed,
retrieval would return results, and the composite would simply never be
matchable.

The same is true of every punctuated form tried:

```
ข้อ_21  →  '21' 'ข้อ'        ข้อ.21  →  '21' 'ข้อ'
ข้อ-21  →  '-21' 'ข้อ'       ข้อ:21  →  '21' 'ข้อ'
```

## Decision

**The composite is the marker concatenated to the number with no separator:
`ข้อ21`.**

Measured, the whole family survives as a single lexeme:

```
ข้อ21    →  'ข้อ21'         วรรค2    →  'วรรค2'
ข้อ21.3  →  'ข้อ21.3'       หมวด4    →  'หมวด4'
ข้อ21/1  →  'ข้อ21/1'       มาตรา44  →  'มาตรา44'
```

and the property the composite exists for holds:

```
document          query     match
ข้อ21 ข้อ 21      ข้อ21     yes
ข้อ22 ข้อ 22      ข้อ21     no
ข้อ21.3 …         ข้อ21     no
ข้อ21 ข้อ 21      ข้อ21.3   no
```

Nothing else changes. The parts are still emitted alongside it, the surface
variants still fold onto one composite before it is built, and which of the two
a query reaches for is still hybrid retrieval's decision to make with numbers.

## Alternatives considered

**Keep `_` and change the text search configuration.** A configuration whose
parser keeps underscores would make 005's notation work as written. It also
means shipping a custom Postgres text search configuration for one character,
and `simple` was chosen in record 002 precisely because it does nothing
surprising — replacing it to rescue a notation inverts that reasoning.

**A punctuated separator that reads more clearly than concatenation** — `ข้อ-21`,
`ข้อ.21`, `ข้อ:21`. All measured, all split. There is no separator that both
reads as a separator to a human and survives a parser that splits on
separators.

**An ASCII transliteration, `clause21`.** Survives as one lexeme, and makes the
index unreadable: debugging a lexical miss means holding a Thai-to-ASCII marker
table in your head while reading `lexeme_source`. The corpus is Thai; the index
should be too.

**Drop the composite and use a phrase query instead.** `to_tsquery` already
renders `ข้อ_21` as `'ข้อ' <-> '21'`, and adjacency does distinguish clause 21
from clause 22 without any composite at all — which is how the first
measurement passed and briefly hid the problem. Rejected for the reason record
005 gave for having the composite in the first place: whether the lexical half
matches by phrase, by conjunction, or by composite is a ranking decision that
needs evaluation numbers, and it cannot be made later if the index never
carried the composite to choose.

## Consequences

- **A document that writes `ข้อ21` without a space is now indistinguishable
  from one that writes `ข้อ 21`.** That is the variant folding record 005 asked
  for, arriving as a property of the encoding rather than as a rule, and it
  means such a document emits the composite twice. Harmless — duplicate
  positions, one lexeme.
- **`ข้อ 21/1` becomes fixable.** Record 005 filed its conflation with `ข้อ 21`
  as a known gap; `ข้อ21/1` surviving as a single lexeme is what the fix needs,
  and the remaining work is in the token builder rather than in the encoding.
  Still not done here, still a follow-up.
- **A composite is no longer visually distinct from ordinary text in
  `lexeme_source`.** `ข้อ_21` announced itself as machine-generated; `ข้อ21`
  does not. Reading a `lexeme_source` by eye no longer tells you which tokens
  the preprocessor added, which is a real cost to debugging, paid because the
  alternative was a token that could not be searched for.
- **This record exists because a notation went unmeasured.** The tokenisation
  tests in `tests/text/` now assert against a live `to_tsvector`, not against a
  Python list alone, so the next encoding that cannot survive the index fails
  before it is written down.
