#!/usr/bin/env python3
"""Summarize the question analytics log: declines, gaps, and cache reuse."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.analytics import read_log
from grad_assistant.config import get_settings


def normalize(question: str) -> str:
    return " ".join(question.lower().split()).rstrip("?.! ")


def summarize(entries: list[dict]) -> str:
    if not entries:
        return "No analytics recorded yet."

    total = len(entries)
    declined = [e for e in entries if e.get("declined")]
    hits = sum(1 for e in entries if e.get("cache_hit"))
    avg_latency = sum(e.get("latency_ms", 0) for e in entries) / total
    avg_confidence = sum(e.get("confidence", 0) for e in entries) / total

    lines = [
        f"Questions: {total}",
        f"Declined: {len(declined)} ({len(declined) / total:.0%})",
        f"Cache hits: {hits} ({hits / total:.0%})",
        f"Avg latency: {avg_latency:.0f} ms",
        f"Avg confidence: {avg_confidence:.2f}",
    ]

    by_class = Counter((e.get("classification") or "unknown") for e in declined)
    if by_class:
        lines.append("\nDeclines by classification:")
        for name, count in by_class.most_common():
            lines.append(f"  {name}: {count}")

    by_program = Counter((e.get("program") or "none") for e in declined)
    if by_program:
        lines.append("\nDeclines by program:")
        for name, count in by_program.most_common():
            lines.append(f"  {name}: {count}")

    declined_questions = Counter(normalize(e["question"]) for e in declined)
    if declined_questions:
        lines.append("\nTop declined questions (corpus shopping list):")
        for question, count in declined_questions.most_common(15):
            lines.append(f"  {count}x {question}")

    repeats = Counter(normalize(e["question"]) for e in entries)
    reused = [(q, c) for q, c in repeats.most_common(15) if c > 1]
    if reused:
        lines.append("\nRepeated questions (cache candidates):")
        for question, count in reused:
            hit_count = sum(
                1 for e in entries if normalize(e["question"]) == question and e.get("cache_hit")
            )
            lines.append(f"  {count}x ({hit_count} cache hits) {question}")

    return "\n".join(lines)


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else get_settings().analytics_path
    entries = read_log(path)
    print(f"Analytics log: {path}\n")
    print(summarize(entries))


if __name__ == "__main__":
    main()
