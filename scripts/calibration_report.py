#!/usr/bin/env python3
"""Confidence calibration: collect (confidence, correct) pairs and fit a remap."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.analytics import read_log
from grad_assistant.config import get_settings


def pairs_from_feedback(entries: list[dict]) -> list[tuple[float, int]]:
    """Thumbs up counts as correct; down and incorrect count as wrong."""
    pairs = []
    for e in entries:
        verdict = e.get("verdict")
        if verdict in {"up", "down", "incorrect"} and "confidence" in e:
            pairs.append((float(e["confidence"]), 1 if verdict == "up" else 0))
    return pairs


def pairs_from_eval(results: dict) -> list[tuple[float, int]]:
    """Eval rows count only when an annotator added a manual correct field."""
    pairs = []
    for row in results.get("pass1", []):
        if isinstance(row.get("correct"), bool):
            pairs.append((float(row.get("confidence", 0.0)), int(row["correct"])))
    return pairs


def isotonic_fit(pairs: list[tuple[float, int]]) -> list[tuple[float, float, float]]:
    """Pool-adjacent-violators fit; returns (conf_low, conf_high, calibrated) blocks."""
    blocks = [[y, 1, x, x] for x, y in sorted(pairs)]
    merged: list[list] = []
    for block in blocks:
        merged.append(list(block))
        while len(merged) > 1 and (
            merged[-2][0] / merged[-2][1] > merged[-1][0] / merged[-1][1]
        ):
            s2, c2, _lo2, hi2 = merged.pop()
            s1, c1, lo1, _hi1 = merged.pop()
            merged.append([s1 + s2, c1 + c2, lo1, hi2])
    return [(lo, hi, s / c) for s, c, lo, hi in merged]


def calibrated(fit: list[tuple[float, float, float]], confidence: float) -> float:
    for lo, hi, value in fit:
        if confidence <= hi:
            return value
    return fit[-1][2] if fit else confidence


def brier_score(pairs: list[tuple[float, int]]) -> float:
    return sum((conf - correct) ** 2 for conf, correct in pairs) / len(pairs)


def reliability_bins(pairs: list[tuple[float, int]], bins: int = 5) -> list[dict]:
    rows = []
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        in_bin = [p for p in pairs if lo <= p[0] < hi or (i == bins - 1 and p[0] == hi)]
        if not in_bin:
            continue
        rows.append({
            "range": f"{lo:.1f}-{hi:.1f}",
            "count": len(in_bin),
            "mean_confidence": round(sum(c for c, _ in in_bin) / len(in_bin), 3),
            "observed_accuracy": round(sum(y for _, y in in_bin) / len(in_bin), 3),
        })
    return rows


def suggest_threshold(fit: list[tuple[float, float, float]], target: float) -> float | None:
    """Lowest raw confidence whose calibrated accuracy reaches the target."""
    for lo, _hi, value in fit:
        if value >= target:
            return round(lo, 3)
    return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Report confidence calibration from feedback and annotated eval runs."
    )
    parser.add_argument("--feedback", help="feedback JSONL (default: FEEDBACK_PATH)")
    parser.add_argument("--eval-results", action="append", default=[],
                        help="eval results JSON with manual 'correct' booleans; repeatable")
    parser.add_argument("--target-accuracy", type=float, default=0.9,
                        help="accuracy the suggested send threshold must reach")
    parser.add_argument("--output", default="data/eval/calibration.json")
    args = parser.parse_args()

    feedback_path = Path(args.feedback) if args.feedback else get_settings().feedback_path
    feedback_pairs = pairs_from_feedback(read_log(feedback_path))
    eval_pairs = []
    for path in args.eval_results:
        eval_pairs.extend(pairs_from_eval(json.loads(Path(path).read_text())))
    pairs = feedback_pairs + eval_pairs

    print(f"Pairs: {len(pairs)} ({len(feedback_pairs)} from feedback, "
          f"{len(eval_pairs)} from annotated eval runs)")
    if len(pairs) < 10:
        print("Not enough labeled data to fit a calibration curve (need at least 10 pairs).")
        print("Collect feedback in the web chat or annotate an eval run with 'correct' fields.")
        return

    fit = isotonic_fit(pairs)
    print(f"\nBrier score (raw confidence): {brier_score(pairs):.4f}")
    print("\nReliability (raw confidence vs observed accuracy):")
    for row in reliability_bins(pairs):
        print(f"  {row['range']}  n={row['count']:3d}  "
              f"predicted={row['mean_confidence']:.2f}  observed={row['observed_accuracy']:.2f}")

    print("\nIsotonic remap (raw range -> calibrated accuracy):")
    for lo, hi, value in fit:
        print(f"  {lo:.2f}-{hi:.2f} -> {value:.2f}")

    threshold = suggest_threshold(fit, args.target_accuracy)
    if threshold is None:
        print(f"\nNo confidence level reaches {args.target_accuracy:.0%} observed accuracy; "
              "keep auto-send off.")
    else:
        print(f"\nSuggested SEND_THRESHOLD for {args.target_accuracy:.0%} accuracy: {threshold}")

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({
        "pairs": len(pairs),
        "brier_raw": round(brier_score(pairs), 4),
        "bins": reliability_bins(pairs),
        "isotonic": [[round(lo, 3), round(hi, 3), round(v, 3)] for lo, hi, v in fit],
        "suggested_send_threshold": threshold,
        "target_accuracy": args.target_accuracy,
    }, indent=2))
    print(f"\nCalibration written to {output}")


if __name__ == "__main__":
    main()
