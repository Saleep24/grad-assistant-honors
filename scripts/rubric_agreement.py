#!/usr/bin/env python3
"""Inter-annotator agreement on the admissions rubric, plus calibration pairs from the labels."""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LABELS = {
    "correctness": ["Correct", "Partly correct", "Incorrect"],
    "groundedness": ["All supported", "Some unsupported", "None supported"],
    "citation_accuracy": ["All accurate", "Some misplaced", "No citations"],
    "completeness": ["Complete", "Partial", "Off topic"],
    "scope": ["Correct scope", "Wrong scope", "Not applicable"],
    "appropriate_refusal": ["Appropriate", "Over-refused", "Should have refused"],
    "clarity": ["Clear", "Somewhat clear", "Unclear"],
}
DESIRED = {
    "correctness": {"Correct"},
    "groundedness": {"All supported"},
    "citation_accuracy": {"All accurate"},
    "completeness": {"Complete"},
    "scope": {"Correct scope", "Not applicable"},
    "appropriate_refusal": {"Appropriate"},
    "clarity": {"Clear"},
}
ALIASES = {"n/a": "Not applicable", "na": "Not applicable"}


def normalize(dimension: str, raw: str, q_id: str) -> str | None:
    value = (raw or "").strip()
    if not value:
        return None
    lookup = {label.lower(): label for label in LABELS[dimension]}
    label = lookup.get(value.lower()) or (
        ALIASES.get(value.lower()) if dimension == "scope" else None
    )
    if label is None:
        raise ValueError(
            f"q_id {q_id}, {dimension}: {raw!r} is not one of {', '.join(LABELS[dimension])}"
        )
    return label


def read_sheet(path: Path) -> dict[str, dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames or []
        missing = [c for c in ["q_id", "confidence", *LABELS] if c not in columns]
        if missing:
            raise ValueError(f"{path} is missing columns: {', '.join(missing)}")
        rows = {}
        for row in reader:
            q_id = row["q_id"].strip()
            rows[q_id] = {
                "question": row.get("question", ""),
                "confidence": float(row["confidence"]),
                **{d: normalize(d, row[d], q_id) for d in LABELS},
            }
    return rows


def cohens_kappa(a: list[str], b: list[str]) -> float | None:
    """None when undefined: no items, or both annotators used one identical label throughout."""
    n = len(a)
    if n == 0:
        return None
    observed = sum(x == y for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    expected = sum(count_a[k] * count_b[k] for k in count_a) / (n * n)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def match_rate(labels: list[str], dimension: str) -> float | None:
    if not labels:
        return None
    return sum(label in DESIRED[dimension] for label in labels) / len(labels)


def agreement_report(sheet_a: dict, sheet_b: dict) -> dict[str, dict]:
    shared = sorted(set(sheet_a) & set(sheet_b), key=_qid_sort_key)
    report = {}
    for d in LABELS:
        both = [q for q in shared if sheet_a[q][d] and sheet_b[q][d]]
        a_labels = [sheet_a[q][d] for q in shared if sheet_a[q][d]]
        b_labels = [sheet_b[q][d] for q in shared if sheet_b[q][d]]
        report[d] = {
            "n_both": len(both),
            "kappa": cohens_kappa([sheet_a[q][d] for q in both], [sheet_b[q][d] for q in both]),
            "match_rate_a": match_rate(a_labels, d),
            "match_rate_b": match_rate(b_labels, d),
        }
    return report


def is_correct(row: dict) -> bool | None:
    if not row["correctness"] or not row["appropriate_refusal"]:
        return None
    return row["correctness"] == "Correct" and row["appropriate_refusal"] == "Appropriate"


def calibration_rows(sheet_a: dict, sheet_b: dict, source: str) -> tuple[list[dict], list[str]]:
    """Rows shaped like eval results pass1; also returns q_ids left out for adjudication."""
    rows, disputed = [], []
    for q in sorted(set(sheet_a) & set(sheet_b), key=_qid_sort_key):
        a, b = is_correct(sheet_a[q]), is_correct(sheet_b[q])
        if source == "a":
            label = a
        elif source == "b":
            label = b
        else:
            label = a if a == b else None
            if a is not None and b is not None and a != b:
                disputed.append(q)
        if label is None:
            continue
        rows.append({
            "q_id": q,
            "question": sheet_a[q]["question"],
            "confidence": sheet_a[q]["confidence"],
            "correct": label,
        })
    return rows, disputed


def _qid_sort_key(q_id: str):
    return (0, int(q_id), "") if q_id.isdigit() else (1, 0, q_id)


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def main() -> None:
    labels_dir = ROOT / "data/eval/labels"
    parser = argparse.ArgumentParser(
        description="Report Cohen's kappa and desired-label match rates per rubric dimension, "
        "and write (confidence, correct) pairs for calibration_report.py."
    )
    parser.add_argument("--a", default=str(labels_dir / "labels_annotator_a.csv"))
    parser.add_argument("--b", default=str(labels_dir / "labels_annotator_b.csv"))
    parser.add_argument("--label-source", choices=["agreed", "a", "b"], default="agreed",
                        help="whose 'correct' label to use; 'agreed' drops disagreements")
    parser.add_argument("--pairs-out", default=str(labels_dir / "calibration_pairs.json"))
    args = parser.parse_args()

    try:
        sheet_a, sheet_b = read_sheet(Path(args.a)), read_sheet(Path(args.b))
    except ValueError as e:
        sys.exit(str(e))

    only_a, only_b = set(sheet_a) - set(sheet_b), set(sheet_b) - set(sheet_a)
    if only_a or only_b:
        print(f"Warning: q_ids only in A: {sorted(only_a)}; only in B: {sorted(only_b)}")

    report = agreement_report(sheet_a, sheet_b)
    print(f"{'dimension':<20} {'n':>3} {'kappa':>6} {'match A':>8} {'match B':>8}")
    for d, r in report.items():
        print(f"{d:<20} {r['n_both']:>3} {_fmt(r['kappa']):>6} "
              f"{_fmt(r['match_rate_a']):>8} {_fmt(r['match_rate_b']):>8}")

    rows, disputed = calibration_rows(sheet_a, sheet_b, args.label_source)
    out = Path(args.pairs_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"label_source": args.label_source, "pass1": rows}, indent=2))
    correct = sum(r["correct"] for r in rows)
    print(f"\nCalibration pairs: {len(rows)} ({correct} correct) written to {out}")
    if disputed:
        print(f"Annotators disagree on 'correct' for q_ids {', '.join(disputed)}; "
              "adjudicate these or rerun with --label-source a or b.")
    print(f"Next: uv run python scripts/calibration_report.py --eval-results {out}")


if __name__ == "__main__":
    main()
