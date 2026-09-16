#!/usr/bin/env python3
"""Evaluation runner with per-question metrics and category aggregates.

Runs the test set through the agent, records latency, cache hits, citation
resolution and confidence per question, aggregates by category, and writes a
timestamped results file. With the eval extra installed, also computes RAGAS
faithfulness and answer relevancy.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.api.dependencies import get_agent, get_llm, get_semantic_cache
from grad_assistant.config import get_settings

ROOT = Path(__file__).resolve().parent.parent
CANNED_FALLBACK_MARKER = "contact the USM Graduate School directly"


def find_test_set(override: str | None) -> Path:
    if override:
        return Path(override)
    candidates = [get_settings().processed_dir / "test_set.json", ROOT / "data/eval/test_set.json"]
    for path in candidates:
        if path.exists():
            return path
    sys.exit(f"No test set found at {' or '.join(str(c) for c in candidates)}")


async def run_one(agent, question: str) -> dict:
    t0 = time.perf_counter()
    state = await agent.ainvoke({"question": question, "retry_count": 0})
    latency = time.perf_counter() - t0

    sources = state.get("sources", []) or []
    canonical = get_settings().canonical_source_url
    citation_resolved = bool(sources) and all(
        s.startswith(canonical) for s in sources
    ) and not any(s.startswith("file://") for s in sources)

    return {
        "question": question,
        "answer": state.get("answer", ""),
        "confidence": state.get("confidence", 0.0),
        "latency_s": round(latency, 2),
        "cache_hit": bool(state.get("cached")),
        "chunks": len(state.get("results") or []),
        "contexts": [r.chunk.enriched_content for r in (state.get("results") or [])],
        "sources": sources,
        "citation_resolved": citation_resolved,
        "classification": state.get("classification", ""),
        "ttl_class": state.get("ttl_class", ""),
        "is_sufficient": state.get("is_sufficient"),
        "is_faithful": state.get("is_faithful"),
        "canned_fallback": CANNED_FALLBACK_MARKER in state.get("answer", ""),
    }


def aggregate(pass1: list[dict], pass2: list[dict]) -> dict:
    lat1 = [r["latency_s"] for r in pass1]
    agg = {
        "questions": len(pass1),
        "mean_latency_s": round(statistics.mean(lat1), 2),
        "median_latency_s": round(statistics.median(lat1), 2),
        "min_latency_s": min(lat1),
        "max_latency_s": max(lat1),
        "mean_confidence": round(statistics.mean(r["confidence"] for r in pass1), 2),
        "with_sources": sum(1 for r in pass1 if r["sources"]),
        "citations_resolved": sum(r["citation_resolved"] for r in pass1),
        "canned_fallbacks": sum(r["canned_fallback"] for r in pass1),
    }
    if pass2:
        agg["cache_pass_questions"] = len(pass2)
        agg["cache_pass_hits"] = sum(r["cache_hit"] for r in pass2)
        hit_lat = [r["latency_s"] for r in pass2 if r["cache_hit"]]
        agg["cache_pass_mean_hit_latency_s"] = (
            round(statistics.mean(hit_lat), 2) if hit_lat else None
        )

    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in pass1:
        by_cat[r.get("category") or "uncategorized"].append(r)
    agg["categories"] = {
        cat: {
            "questions": len(rows),
            "mean_latency_s": round(statistics.mean(r["latency_s"] for r in rows), 2),
            "mean_confidence": round(statistics.mean(r["confidence"] for r in rows), 2),
            "citations_resolved": sum(r["citation_resolved"] for r in rows),
        }
        for cat, rows in sorted(by_cat.items())
    }
    return agg


def run_ragas(pass1: list[dict]) -> dict | None:
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import answer_relevancy, faithfulness
    except ImportError:
        print("\nRAGAS not installed, skipping. Install with: pip install 'grad-assistant[eval]'")
        return None

    rows = [
        {"question": r["question"], "answer": r["answer"],
         "contexts": r["contexts"], "ground_truth": r.get("ground_truth", "")}
        for r in pass1 if r["contexts"]
    ]
    if not rows:
        print("\nNo contexts captured, skipping RAGAS.")
        return None
    print(f"\nComputing RAGAS metrics on {len(rows)} questions...")
    score = evaluate(Dataset.from_list(rows), metrics=[faithfulness, answer_relevancy])
    scores = {metric: round(float(value), 4) for metric, value in score.items()}
    for metric, value in scores.items():
        print(f"  {metric}: {value:.4f}")
    return scores


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-set", help="path to test_set.json")
    parser.add_argument("--cache-pass", type=int, default=5, metavar="N",
                        help="rerun the first N questions through the semantic cache (0 disables)")
    parser.add_argument("--output-dir", default=str(ROOT / "data/eval/results"))
    args = parser.parse_args()

    test_set_path = find_test_set(args.test_set)
    test_set = json.loads(test_set_path.read_text())
    total = len(test_set)
    print(f"Test set: {test_set_path} ({total} questions)")

    agent = get_agent()
    llm = get_llm()
    await get_semantic_cache().ensure_ready()

    pass1: list[dict] = []
    for i, item in enumerate(test_set, 1):
        r = await run_one(agent, item["question"])
        r["ground_truth"] = item.get("ground_truth", "")
        r["category"] = item.get("category", "")
        pass1.append(r)
        print(
            f"[P1 {i:02d}/{total:02d}] {r['latency_s']:6.2f}s conf={r['confidence']:.2f} "
            f"cache={'HIT' if r['cache_hit'] else 'miss'} chunks={r['chunks']} "
            f"cite={'ok' if r['citation_resolved'] else 'NO'} :: {item['question'][:60]}",
            flush=True,
        )

    pass2: list[dict] = []
    for i, item in enumerate(test_set[: args.cache_pass], 1):
        r = await run_one(agent, item["question"])
        pass2.append(r)
        print(
            f"[P2 {i:02d}/{args.cache_pass:02d}] {r['latency_s']:6.2f}s "
            f"conf={r['confidence']:.2f} "
            f"cache={'HIT' if r['cache_hit'] else 'miss'} :: {item['question'][:60]}",
            flush=True,
        )

    agg = aggregate(pass1, pass2)
    ragas_scores = run_ragas(pass1)

    u = llm.usage
    results = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "test_set": str(test_set_path),
        "aggregates": agg,
        "ragas": ragas_scores,
        "usage": {"calls": u.calls, "prompt_tokens": u.prompt_tokens,
                  "completion_tokens": u.completion_tokens},
        "pass1": pass1,
        "pass2": pass2,
    }

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"eval_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output_path.write_text(json.dumps(results, indent=2))

    print("\n" + json.dumps({k: v for k, v in agg.items() if k != "categories"}, indent=2))
    print(json.dumps(agg["categories"], indent=2))
    print(f"\nResults written to {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
