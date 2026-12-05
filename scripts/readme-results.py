"""Copy the evaluation results into the README, between its result markers.

The README's numbers come from evals/results/ and from nowhere else; this is
the only thing that writes them there.

    python scripts/readme-results.py
"""

import json
import pathlib
import re

root = pathlib.Path(__file__).resolve().parent.parent
results = root / "evals" / "results"
meta = json.loads((results / "retrieval.json").read_text())
full = json.loads((results / "full.json").read_text())
a, m = full["answerable"], full["must_abstain"]
r = meta["retrieval"]


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%"


false_abstain = a["n"] - a["answered"] - a.get("errors", 0)
block = f"""<!-- results:start -->
Measured {meta["run"]["date"]} on {meta["corpus"]["documents"]} synthetic regulations
({meta["corpus"]["children"]} retrievable chunks), {a["n"]} answerable and {m["n"]}
must-abstain questions, embedding `{meta["run"]["embedding_profile"]}`, generator
`{full["generator"]}` on a laptop CPU, Gate 1 floor {full["floor"]}.

| Metric | Result |
| --- | --- |
| **Answer accuracy** — answerable questions answered with the expected value | **{pct(a["correct"], a["n"])}** ({a["correct"]}/{a["n"]}) |
| **Citation correctness** — answered questions citing the expected clause | **{pct(a["citation_correct"], a["answered"])}** ({a["citation_correct"]}/{a["answered"]}) |
| **Abstention rate** on must-abstain questions (higher is better) | **{pct(m["abstained"], m["n"])}** ({m["abstained"]}/{m["n"]}) |
| False abstention on answerable questions (lower is better) | {pct(false_abstain, a["n"])} ({false_abstain}/{a["n"]}) |
| Retrieval hit@5 / hit@20 / MRR@20 (no generator) | {r["hit@5"]:.3f} / {r["hit@20"]:.3f} / {r["mrr@20"]:.3f} |

Must-abstain questions answered anyway, by category: `{m["answered_by_category"] or "none"}`.
Abstentions on must-abstain questions by gate: `{m["abstained_by_gate"]}`.
Full tables, per-category breakdown and the floor sweep:
[`evals/results/summary.md`](./evals/results/summary.md); retrieval ablation:
[`evals/results/ablation.md`](./evals/results/ablation.md).
<!-- results:end -->"""

readme = root / "README.md"
text = readme.read_text()
readme.write_text(re.sub(r"<!-- results:start -->.*<!-- results:end -->", block, text, flags=re.S))
print(block)
