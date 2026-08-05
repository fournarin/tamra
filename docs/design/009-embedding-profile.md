# 009 — Embedding profile and the vector write path

**Status:** Accepted · **Date:** 2026-08-05
**Supersedes:** the child budget constant in
[record 008](./008-chunking.md) and the `~300 tokens` figure in
[record 002](./002-data-model-and-ingestion.md), for the reason record 008 gave
itself. Both records' reasoning stands; only the number moves.

## Context

[Record 001](./001-tech-stack.md) chose "a small multilingual model by default,
with a larger, higher-quality profile selectable by configuration", and bound
the whole stack to one constraint: a reviewer with a laptop, no GPU and no API
key gets from `git clone` to a working answer in under five minutes.

Nothing since has named a model. Three things were left to whoever did:

1. What runs the model. The obvious answer costs about a gigabyte before any
   weights are downloaded.
2. What dimension the `chunks.embedding` column should be. It currently says
   1024, on the strength of a code comment claiming that "the multilingual
   defaults in record 001 emit 1024 dimensions".
3. What the chunker's token budget is denominated in. Record 008 said "what the
   embedding model counts" and left a placeholder, because no model existed.

All three were settled by measurement rather than by reading documentation, and
two of them turned out to contradict what the repository already asserted.

## Decision

### The runtime is ONNX, not PyTorch

`fastembed` runs quantised ONNX models on CPU. Measured, installed:

```
fastembed + onnxruntime      135 MB
sentence-transformers + torch (CPU wheel)   ~900 MB before any model
```

Record 001's five-minute constraint is not a preference to trade against — it
is the difference between a demo that runs and a screenshot. A dependency tree
that is most of a gigabyte spends the budget before a single weight has been
fetched.

The cost is a smaller catalogue. `fastembed` does not carry
`intfloat/multilingual-e5-small`, which would otherwise have been the obvious
default: 384 dimensions, retrieval-tuned, and small. That absence shapes the
next decision.

### Default `paraphrase-multilingual-MiniLM-L12-v2`, quality profile `multilingual-e5-large`

The multilingual options the runtime offers, measured:

| Model | Dim | Download | Verdict |
| --- | --- | --- | --- |
| `paraphrase-multilingual-MiniLM-L12-v2` | 384 | 0.22 GB | default |
| `intfloat/multilingual-e5-large` | 1024 | 2.24 GB | quality profile |

2.24 GB is six minutes on a fifty-megabit connection, before the first
question. That settles it against e5-large as the default regardless of its
better quality.

Sanity-checked on the corpus's own language rather than assumed — the question
`"นักศึกษาต้องลงทะเบียนกี่หน่วยกิต"` against four passages:

```
+9.514  ข้อ 21 …ลงทะเบียนเรียนไม่น้อยกว่าเก้าหน่วยกิต…
+6.800  ข้อ 30 …คะแนนเฉลี่ยสะสมต่ำกว่า 1.50…
+5.577  ข้อ 22 …การเพิ่มและถอนรายวิชา…
-1.518  The quick brown fox jumps over the lazy dog
```

The right clause first and the English distractor last. That is a smoke test,
not evidence of retrieval quality; Phase 2 is where quality becomes a number.

The default is a symmetric similarity model, not an asymmetric retrieval one —
a real handicap for short questions against long passages, accepted because
record 004 puts clause identity in the lexical half and the dense half is one of
two retrievers, and because record 001 already states that reported numbers are
against the reproducible profile rather than the best one.

### The column becomes `vector(384)`

The comment in the schema is wrong. Verified from the models' own configs:

```
intfloat/multilingual-e5-small   384
intfloat/multilingual-e5-base    768
intfloat/multilingual-e5-large  1024
BAAI/bge-m3                     1024
```

"The multilingual defaults emit 1024" is true of two of them and false of the
one the plan named as the default. Migration `0003` takes the column to 384 to
match the profile that actually ships.

384 also keeps a door open. If `multilingual-e5-small` becomes reachable — a
better model at the same width — switching to it costs a re-embed and no DDL at
all. Choosing 768 or 1024 would have made that a migration.

### Vectors are normalised here, not assumed to arrive normalised

Measured, on the default model:

```
L2 norms of four returned vectors: 3.3417  3.4934  3.7504  5.3851
```

Not unit length. The schema comment on the HNSW index says the operator class is
"cosine, to match the normalised embeddings the default profile emits" — the
second half of that sentence is false.

Nothing is broken today, because `vector_cosine_ops` divides by the norms. The
danger is the change that looks free later: swapping to `vector_ip_ops` for
speed is correct only on unit vectors, and on these it would silently rank by
magnitude. So the write path normalises explicitly and a test asserts it, rather
than depending on a property of whichever model is configured.

### The child budget is the model's input limit

Measured on the default model:

```
tokenizer truncation: {'max_length': 128, 'strategy': 'longest_first', 'direction': 'right'}
```

Record 002 wrote "children (~300 tokens)" before any model existed, and record
008 carried that constant while establishing the principle that makes it wrong:
the number that matters is whether the embedder sees the whole chunk. It does
not. A 300-token child under this profile is truncated to 128, and the vector
then represents a prefix while the row claims the passage — silently, with no
error at ingest and no symptom except worse retrieval.

**The child budget is `min(the profile's input limit, the target in record
002)`.** For the default profile that is 128; for e5-large it would be 512, and
record 002's 300 would bind instead. It is a property of the profile, not a
constant.

Record 008's placeholder counter is optimistic in the dangerous direction.
Measured against the real tokenizer:

```
segmenter 13 → model 20      ข้อ 21 นักศึกษาต้องลงทะเบียน…
segmenter 17 → model 20      ข้อ 30 นักศึกษาที่มีคะแนน…
segmenter 11 → model 14      The registrar shall publish…
```

Between 1.2× and 1.5× under. A chunker trusting it would have produced children
comfortably over a limit it could not see.

### Query and passage prefixes belong to the provider

E5 models require `"query: "` and `"passage: "` prefixes and degrade without
them; the default model requires none. Which prefix goes on which side is
therefore a property of the profile, and neither ingest nor retrieval may
decide it locally.

This is the same failure as record 005's segmenter, one layer along: prefix at
ingest and not at query, or the wrong way round, and every search returns worse
results with nothing raising an error. One provider object owns both directions,
exposes `embed_passages` and `embed_query` separately, and there is no third way
to reach the model.

### The profile string names everything that changes a vector

`documents.embedding_profile` records model, dimension, and runtime version:

```
paraphrase-multilingual-MiniLM-L12-v2/384/fastembed-0.8.0
```

The runtime version is there because it moved under us during this work.
`fastembed` 0.8.0 warns, at load time, that it now mean-pools where it used to
take the CLS embedding — different vectors from the same model and the same
code. Without the version in the profile, a corpus indexed either side of that
change is indistinguishable.

### A dimension mismatch fails at write

The width is checked against the column's before insert. pgvector rejects a
wrong-width vector anyway, but at the far end of a batch and with an error that
names the row rather than the profile. Failing at the boundary makes a
misconfigured provider a startup-shaped problem rather than a partially indexed
document.

## Alternatives considered

**`sentence-transformers` with `intfloat/multilingual-e5-small`.** The model
this project actually wants: 384 dimensions, retrieval-tuned, asymmetric
prefixes, well understood. It arrives behind roughly a gigabyte of PyTorch that
is used to run one small encoder on CPU. Revisit if the runtime gains the model,
which costs a re-embed and no migration.

**`multilingual-e5-large` as the default.** Better on every quality axis and
already matching the current column width, so no migration at all. Six minutes
of download before the first question, against a five-minute promise the README
makes and CI checks.

**Keep the column at 1024 and pad shorter vectors.** No migration. Cosine
distance over padded vectors is not cosine distance over the originals, so it
would trade a schema change for wrong results.

**Let the column width follow configuration.** Column widths are DDL; a setting
that silently implies a migration is worse than a migration.

**Normalise in the query path only.** Half the work, and it makes cosine
distance between a unit query vector and a non-unit passage vector — which is
not cosine distance between the passages, so ranking would shift with passage
length.

**Trust the provider to normalise.** What the code did until it was measured.

## Consequences

- **Children are now short.** 128 model tokens is roughly one or two sentences
  of a regulation. Retrieval gets more precise and more fragmented, and parent
  expansion carries more of the burden of giving the generator something
  coherent. Whether that trade lands well is a Phase 2 measurement.
- **Switching to the quality profile is a migration plus a full re-embed**, not
  a configuration change — 384 to 1024 is DDL. Record 002 anticipated this and
  `documents.embedding_profile` is what says which rows are stale.
- **A `fastembed` bump can change every vector in the corpus** without a line
  changing here, exactly as a PyThaiNLP bump can change every lexeme. The
  profile string makes it detectable; nothing yet makes it *loud*, and a pinned
  test in the same spirit as the tokenisation one belongs with the code.
- **The default model is the weakest component in the pipeline**, chosen for
  reproducibility over quality. That is stated in the evaluation write-up rather
  than left for a reader to discover in the numbers.
- **This record moved a number two earlier records asserted.** Both were written
  before a model existed, and record 008 named the principle that decides it.
  The house rule held: the constant moved in a new record, and neither of the
  old ones was edited.
