# Corpus sources

The corpus is Thai higher-education academic regulations — see
[design record 004](../../docs/design/004-corpus-domain.md) for why this domain
and not another, and [record 000](../../docs/design/000-clean-room-protocol.md)
for the rule this file enforces.

Every document under `data/corpus/` is listed here **before** it is added. A
file with no row in this table does not belong in the repository, and
`scripts/pre-publish-check.sh` fails the push if one appears.

## What may be added

**Regulations of Thai state agencies.** Ministry regulations, announcements,
and orders (อว.), and the academic regulations published by public
universities. Thai Copyright Act §7(1)–(2) places these outside copyright
altogether — not a permissive licence that could be revoked, but material
copyright never attached to. Record the §7 basis and the source URL.

**Documents written for this project.** Marked synthetic, so that no reader
mistakes one for a regulation that governs anyone.

Nothing else. In particular: nothing from any employer, past or present, and
nothing from a private institution, whose publications §7 does not cover.

## Effective dates are part of the record

Regulations are amended. A superseded clause cited confidently is exactly the
failure this project exists to prevent, so each row carries the version and its
effective date, and the retrieval date fixes what was current when the document
was captured.

| File | Kind | Origin | Basis | Version / effective | Retrieved |
| --- | --- | --- | --- | --- | --- |
| `tharawadi-undergraduate-regulation.md` | Synthetic regulation | Written for this project ([record 010](../../docs/design/010-synthetic-corpus.md)); Tharawadi University is fictional | Original work, MIT with the repository | fictional "พ.ศ. 2567" | 2026-12-05 (written) |
| `silathong-undergraduate-regulation.md` | Synthetic regulation | Written for this project (record 010); Silathong University is fictional | Original work, MIT with the repository | fictional "พ.ศ. 2566" | 2026-12-05 (written) |
| `wanalai-undergraduate-regulation.md` | Synthetic regulation, Thai digits | Written for this project (record 010); Wanalai University is fictional | Original work, MIT with the repository | fictional "พ.ศ. ๒๕๖๘" | 2026-12-05 (written) |
