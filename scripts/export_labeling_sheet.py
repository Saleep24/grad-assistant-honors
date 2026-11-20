#!/usr/bin/env python3
"""Turn an evaluation results JSON into blank rubric labeling sheets, one per annotator."""

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIMENSIONS = [
    "correctness",
    "groundedness",
    "citation_accuracy",
    "completeness",
    "scope",
    "appropriate_refusal",
    "clarity",
]
COLUMNS = ["q_id", "question", "ground_truth", "answer", "sources", "confidence",
           *DIMENSIONS, "notes"]
ANNOTATORS = ["a", "b"]


def latest_results(results_dir: Path) -> Path:
    runs = sorted(results_dir.glob("eval_*.json"))
    if not runs:
        sys.exit(f"No eval_*.json files in {results_dir}")
    return runs[-1]


def sheet_rows(results: dict) -> list[dict]:
    rows = []
    for i, r in enumerate(results.get("pass1", []), 1):
        sources = r.get("sources") or []
        row = {
            "q_id": i,
            "question": r.get("question", ""),
            "ground_truth": r.get("ground_truth", ""),
            "answer": r.get("answer", ""),
            "sources": "; ".join(f"[{n}] {url}" for n, url in enumerate(sources, 1)),
            "confidence": round(float(r.get("confidence", 0.0)), 2),
        }
        row.update({d: "" for d in DIMENSIONS})
        row["notes"] = ""
        rows.append(row)
    return rows


def write_sheet(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel shows curly quotes and accents correctly
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Write blank rubric labeling sheets from an evaluation results JSON."
    )
    parser.add_argument("results", nargs="?",
                        help="eval results JSON (default: newest in data/eval/results)")
    parser.add_argument("--out-dir", default=str(ROOT / "data/eval/labels"))
    parser.add_argument("--force", action="store_true",
                        help="overwrite existing sheets, which may already hold labels")
    args = parser.parse_args()

    results_path = Path(args.results) if args.results else latest_results(
        ROOT / "data/eval/results"
    )
    rows = sheet_rows(json.loads(results_path.read_text()))
    if not rows:
        sys.exit(f"No pass1 rows in {results_path}")

    out_dir = Path(args.out_dir)
    targets = [out_dir / f"labels_annotator_{a}.csv" for a in ANNOTATORS]
    existing = [t for t in targets if t.exists()]
    if existing and not args.force:
        sys.exit(f"Refusing to overwrite {', '.join(map(str, existing))}; pass --force.")

    for target in targets:
        write_sheet(rows, target)
        print(f"Wrote {len(rows)} rows to {target}")
    print(f"Source: {results_path}")


if __name__ == "__main__":
    main()
