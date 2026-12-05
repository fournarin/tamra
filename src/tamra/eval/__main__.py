"""``python -m tamra.eval --suite golden [--full]`` — design record 016.

Creates an isolated database, ingests ``data/corpus/`` through the worker's
pipeline, asks every golden question through the ask endpoint's function, and
writes ``evals/results/``. Nothing is mocked.
"""

import argparse
import asyncio
import json
import os
import platform
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from tamra.answer import answer, retrieval_settings
from tamra.core.config import Settings, get_settings
from tamra.db.models import Document
from tamra.embedding.fastembed import FastEmbedProvider
from tamra.eval.scoring import accepted, choose_floor, clause_span, overlaps, sweep
from tamra.generation import GeneratorError, get_generator
from tamra.ingest.pipeline import load_artifact, run_job
from tamra.ingest.service import submit
from tamra.retrieval.pipeline import retrieve
from tamra.retrieval.store import PgVectorStore
from tamra.storage import StorageBackend, storage_at

FLOORS = [round(0.30 + 0.025 * i, 3) for i in range(21)]


def _url(base: str, database: str) -> str:
    return urlunsplit(urlsplit(base)._replace(path=f"/{database}"))


def provision(base_url: str, database: str) -> str:
    """Drop, create, and migrate the evaluation database."""
    from alembic import command
    from alembic.config import Config

    admin = sa.create_engine(_url(base_url, "postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)'))
        conn.execute(sa.text(f'CREATE DATABASE "{database}"'))
    admin.dispose()
    target = _url(base_url, database)
    previous = os.environ.get("TAMRA_DATABASE_URL")
    os.environ["TAMRA_DATABASE_URL"] = target  # alembic's env.py reads settings
    get_settings.cache_clear()
    try:
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        if previous is None:
            os.environ.pop("TAMRA_DATABASE_URL", None)
        else:
            os.environ["TAMRA_DATABASE_URL"] = previous
        get_settings.cache_clear()
    return target


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


async def ingest_corpus(
    engine: AsyncEngine, storage: StorageBackend, provider: FastEmbedProvider, corpus: Path
) -> dict[str, dict[str, Any]]:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(corpus.glob("*.md")):
        if path.name == "SOURCES.md":
            continue
        async with maker() as session:
            result = await submit(
                session, storage, data=path.read_bytes(), filename=path.name, mime="text/markdown"
            )
        assert result.job is not None
        state = await run_job(result.job.id, engine=engine, storage=storage, provider=provider)
        if state != "ready":
            raise SystemExit(f"{path.name} did not ingest: {state}")
        async with maker() as session:
            document = await session.get(Document, result.document.id)
            assert document is not None
            artifact = await load_artifact(storage, document)
            chunks = await session.scalar(
                sa.text(
                    "SELECT count(*) FROM chunks WHERE document_id = :d AND parent_id IS NOT NULL"
                ),
                {"d": document.id},
            )
        documents[path.name] = {"id": document.id, "text": artifact.text, "children": chunks}
    return documents


def _expected(item: dict[str, Any], docs: dict[str, dict[str, Any]]) -> tuple[Any, tuple[int, int]]:
    doc = docs[item["document"]]
    span = clause_span(doc["text"], item["clause"])
    if span is None:
        raise SystemExit(f"{item['id']}: {item['clause']} not found in {item['document']}")
    return doc["id"], span


async def run_retrieval(
    engine: AsyncEngine,
    provider: FastEmbedProvider,
    settings: Settings,
    docs: dict[str, dict[str, Any]],
    answerable: list[dict[str, Any]],
    must_abstain: list[dict[str, Any]],
) -> dict[str, Any]:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    rsettings = retrieval_settings(settings)
    rows: list[dict[str, Any]] = []
    async with maker() as session:
        for item in [*answerable, *must_abstain]:
            result = await retrieve(
                item["question"],
                store=PgVectorStore(session),
                provider=provider,
                settings=rsettings,
            )
            row: dict[str, Any] = {
                "id": item["id"],
                "set": "answerable" if "document" in item else "must_abstain",
                "category": item["category"],
                "best_cosine": result.best_cosine,
            }
            if "document" in item:
                doc_id, span = _expected(item, docs)
                ranks = [
                    rank
                    for rank, c in enumerate(result.candidates, 1)
                    if c.hit.document_id == doc_id
                    and overlaps((c.hit.char_start, c.hit.char_end), span)
                ]
                row["first_relevant_rank"] = ranks[0] if ranks else None
            rows.append(row)

    ans = [r for r in rows if r["set"] == "answerable"]
    must = [r for r in rows if r["set"] == "must_abstain"]

    def hit(k: int) -> float:
        return sum(
            1 for r in ans if r["first_relevant_rank"] and r["first_relevant_rank"] <= k
        ) / len(ans)

    points = sweep([r["best_cosine"] for r in ans], [r["best_cosine"] for r in must], FLOORS)
    chosen = choose_floor(points)
    at_current = sweep(
        [r["best_cosine"] for r in ans],
        [r["best_cosine"] for r in must],
        [settings.relevance_floor],
    )[0]
    return {
        "hit@1": hit(1),
        "hit@5": hit(5),
        "hit@20": hit(20),
        "mrr@20": sum(1 / r["first_relevant_rank"] for r in ans if r["first_relevant_rank"])
        / len(ans),
        "gate_1_at_configured_floor": {
            "floor": settings.relevance_floor,
            "answerable_pass": at_current.answerable_pass,
            "must_abstain_block": at_current.must_abstain_block,
        },
        "floor_sweep": [
            {
                "floor": p.floor,
                "answerable_pass": p.answerable_pass,
                "must_abstain_block": p.must_abstain_block,
                "balanced": p.balanced,
            }
            for p in points
        ],
        "chosen_floor": {
            "floor": chosen.floor,
            "balanced": chosen.balanced,
            "answerable_pass": chosen.answerable_pass,
            "must_abstain_block": chosen.must_abstain_block,
        },
        "questions": rows,
    }


async def run_full(
    engine: AsyncEngine,
    provider: FastEmbedProvider,
    settings: Settings,
    docs: dict[str, dict[str, Any]],
    answerable: list[dict[str, Any]],
    must_abstain: list[dict[str, Any]],
) -> dict[str, Any]:
    generator = get_generator()
    maker = async_sessionmaker(engine, expire_on_commit=False)
    rows: list[dict[str, Any]] = []
    for n, item in enumerate([*answerable, *must_abstain], 1):
        started = time.perf_counter()
        try:
            async with maker() as session:
                result = await answer(
                    item["question"],
                    session=session,
                    provider=provider,
                    generator=generator,
                    settings=settings,
                )
        except (GeneratorError, sa.exc.OperationalError) as exc:
            # Counted, never scored as an abstention: it says nothing about evidence.
            rows.append(
                {
                    "id": item["id"],
                    "set": "answerable" if "document" in item else "must_abstain",
                    "category": item["category"],
                    "outcome": "error",
                    "gate": None,
                    "error": str(exc),
                    "correct": False,
                    "citation_correct": False,
                    "seconds": round(time.perf_counter() - started, 2),
                }
            )
            print(f"  {item['id']} error: {exc}", flush=True)
            continue
        row: dict[str, Any] = {
            "id": item["id"],
            "set": "answerable" if "document" in item else "must_abstain",
            "category": item["category"],
            "outcome": str(result.outcome),
            "gate": result.report.get("gate"),
            "declined": result.report.get("gate_2", {}).get("declined", False),
            "answer": result.text,
            "seconds": round(time.perf_counter() - started, 2),
        }
        if "document" in item:
            doc_id, span = _expected(item, docs)
            row["correct"] = result.outcome == "answered" and accepted(result.text, item["accept"])
            row["citation_correct"] = result.outcome == "answered" and any(
                c.document_id == doc_id and overlaps((c.char_start, c.char_end), span)
                for c in result.citations
            )
        rows.append(row)
        print(
            f"  [{n}/{len(answerable) + len(must_abstain)}] {item['id']} {row['outcome']}",
            flush=True,
        )

    ans = [r for r in rows if r["set"] == "answerable"]
    must = [r for r in rows if r["set"] == "must_abstain"]
    answered = [r for r in ans if r["outcome"] == "answered"]
    return {
        "generator": generator.name,
        "floor": settings.relevance_floor,
        "answerable": {
            "n": len(ans),
            "answered": len(answered),
            "correct": sum(r["correct"] for r in ans),
            "citation_correct": sum(r["citation_correct"] for r in ans),
            "abstained_by_gate": dict(
                Counter(r["gate"] for r in ans if r["outcome"].startswith("abstained"))
            ),
            "errors": sum(1 for r in ans if r["outcome"] == "error"),
        },
        "must_abstain": {
            "n": len(must),
            "abstained": sum(1 for r in must if r["outcome"].startswith("abstained")),
            "errors": sum(1 for r in must if r["outcome"] == "error"),
            "abstained_by_gate": dict(
                Counter(r["gate"] for r in must if r["outcome"].startswith("abstained"))
            ),
            "answered_by_category": dict(
                Counter(r["category"] for r in must if r["outcome"] == "answered")
            ),
        },
        "by_category": {
            cat: {
                "n": sum(1 for r in rows if r["category"] == cat),
                "answered": sum(
                    1 for r in rows if r["category"] == cat and r["outcome"] == "answered"
                ),
                "correct": sum(1 for r in rows if r["category"] == cat and r.get("correct")),
            }
            for cat in sorted({r["category"] for r in rows})
        },
        "median_seconds": sorted(r["seconds"] for r in rows)[len(rows) // 2],
        "questions": rows,
    }


def _pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def summarise(out: Path) -> str:
    meta = json.loads((out / "retrieval.json").read_text())
    r = meta["retrieval"]
    lines = [
        "# Evaluation results",
        "",
        "Generated by `python -m tamra.eval --suite golden"
        + (" --full" if (out / "full.json").exists() else "")
        + "`. Do not edit by hand.",
        "",
        f"- Run: {meta['run']['date']} · corpus: {meta['corpus']['documents']} synthetic documents, "
        f"{meta['corpus']['children']} retrievable chunks (record 010)",
        f"- Questions: {meta['sets']['answerable']} answerable, "
        f"{meta['sets']['must_abstain']} must-abstain",
        f"- Embedding: `{meta['run']['embedding_profile']}` · lexical mode `{meta['run']['lexical_mode']}` · "
        f"RRF k = {meta['run']['rrf_k']} · reranker: not built",
        "",
        "## Retrieval (no generator)",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| hit@1 | {r['hit@1']:.3f} |",
        f"| hit@5 | {r['hit@5']:.3f} |",
        f"| hit@20 | {r['hit@20']:.3f} |",
        f"| MRR@20 | {r['mrr@20']:.3f} |",
        "",
        "## Gate 1 floor sweep",
        "",
        f"Configured floor: **{r['gate_1_at_configured_floor']['floor']}** — answerable pass "
        f"{_pct(r['gate_1_at_configured_floor']['answerable_pass'], 1)}, must-abstain block "
        f"{_pct(r['gate_1_at_configured_floor']['must_abstain_block'], 1)}. "
        f"Rule-chosen floor (max balanced accuracy, ties low): **{r['chosen_floor']['floor']}**.",
        "",
        "| Floor | Answerable pass | Must-abstain block | Balanced |",
        "| --- | --- | --- | --- |",
    ]
    for p in r["floor_sweep"]:
        lines.append(
            f"| {p['floor']:.3f} | {_pct(p['answerable_pass'], 1)} | "
            f"{_pct(p['must_abstain_block'], 1)} | {p['balanced']:.3f} |"
        )
    if (out / "full.json").exists():
        f = json.loads((out / "full.json").read_text())
        a, m = f["answerable"], f["must_abstain"]
        lines += [
            "",
            f"## End to end (`{f['generator']}`, floor {f['floor']})",
            "",
            "| Metric | Value | Count |",
            "| --- | --- | --- |",
            f"| Answer accuracy (answerable) | {_pct(a['correct'], a['n'])} | {a['correct']}/{a['n']} |",
            f"| Citation correctness (of answered) | {_pct(a['citation_correct'], a['answered'])} | "
            f"{a['citation_correct']}/{a['answered']} |",
            f"| Abstention rate, must-abstain (higher is better) | {_pct(m['abstained'], m['n'])} | "
            f"{m['abstained']}/{m['n']} |",
            f"| False abstention, answerable (lower is better) | {_pct(a['n'] - a['answered'] - a['errors'], a['n'])} | {a['n'] - a['answered'] - a['errors']}/{a['n']} |",
            f"| Generator errors, all questions | {a['errors'] + m['errors']} | |",
            "",
            f"Must-abstain questions stopped by gate: `{m['abstained_by_gate']}`; answered anyway, by "
            f"category: `{m['answered_by_category']}`.",
            f"Answerable questions abstained by gate: `{a['abstained_by_gate']}`. "
            f"Median seconds per question: {f['median_seconds']}.",
            "",
            "| Category | n | Answered | Correct |",
            "| --- | --- | --- | --- |",
        ]
        for cat, c in f["by_category"].items():
            lines.append(f"| {cat} | {c['n']} | {c['answered']} | {c['correct']} |")
    text = "\n".join(lines) + "\n"
    (out / "summary.md").write_text(text)
    return text


async def main_async(args: argparse.Namespace) -> None:
    settings = get_settings()
    url = provision(settings.database_url, args.database)
    # Pre-ping: a generation takes tens of seconds, and Docker Desktop's port
    # forwarding drops idle connections; a stale pooled one ended the first run.
    engine = create_async_engine(url, pool_pre_ping=True)
    provider = FastEmbedProvider(
        model=settings.embedding_model, cache_dir=str(settings.model_cache_dir)
    )
    golden = Path("evals") / args.suite
    answerable, must_abstain = (
        load(golden / "answerable.jsonl"),
        load(golden / "must_abstain.jsonl"),
    )
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tamra-eval-") as scratch:
        storage = storage_at(Path(scratch))
        print("ingesting corpus", flush=True)
        docs = await ingest_corpus(engine, storage, provider, Path(args.corpus))
        print("retrieval suite", flush=True)
        retrieval = await run_retrieval(engine, provider, settings, docs, answerable, must_abstain)
        meta = {
            "run": {
                "date": datetime.now(UTC).date().isoformat(),
                "python": platform.python_version(),
                "embedding_profile": provider.profile,
                "lexical_mode": settings.lexical_mode,
                "rrf_k": settings.rrf_k,
            },
            "corpus": {
                "documents": len(docs),
                "children": sum(d["children"] for d in docs.values()),
            },
            "sets": {"answerable": len(answerable), "must_abstain": len(must_abstain)},
            "retrieval": retrieval,
        }
        (out / "retrieval.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
        if args.full:
            print("end-to-end suite", flush=True)
            full = await run_full(engine, provider, settings, docs, answerable, must_abstain)
            (out / "full.json").write_text(json.dumps(full, ensure_ascii=False, indent=1))
    await engine.dispose()
    print(summarise(out))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tamra.eval", description=__doc__)
    parser.add_argument("--suite", default="golden")
    parser.add_argument("--full", action="store_true", help="also run generation (needs the LLM)")
    parser.add_argument("--database", default="tamra_eval")
    parser.add_argument("--corpus", default="data/corpus")
    parser.add_argument("--out", default="evals/results")
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
