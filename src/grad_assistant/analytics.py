"""Local question analytics, one JSON line per answered question, no user identity."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import structlog

logger = structlog.get_logger()

_LATENCY_EDGES_MS = [250, 500, 1000, 2000, 4000, 8000]
_MAX_LINES = 200_000


class QuestionLog:
    def __init__(self, path: Path):
        self.path = path

    def record(
        self,
        *,
        question: str,
        classification: str | None,
        program: str | None,
        confidence: float,
        latency_ms: float,
        cache_hit: bool,
        declined: bool,
    ) -> None:
        entry = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "question": question,
            "classification": classification,
            "program": program,
            "confidence": round(confidence, 3),
            "latency_ms": round(latency_ms, 1),
            "cache_hit": cache_hit,
            "declined": declined,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            logger.exception("analytics_write_failed", path=str(self.path))


class NoOpQuestionLog:
    """Inert log for when ANALYTICS_ENABLED=false."""

    def record(self, **kwargs) -> None:
        return None


def _iter_log(path: Path, max_lines: int = _MAX_LINES, flags: dict | None = None):
    if not path.exists():
        return
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= max_lines:
                if flags is not None:
                    flags["truncated"] = True
                logger.warning("analytics_log_truncated", max_lines=max_lines)
                return
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("analytics_bad_line", line=line[:80])
                continue
            if isinstance(entry, dict):
                yield entry


def _normalize_question(question: str) -> str:
    return " ".join(question.lower().split()).rstrip("?.! ")


def _percentile(sorted_values: list[float], q: float) -> float | None:
    if not sorted_values:
        return None
    rank = max(0, math.ceil(q * len(sorted_values)) - 1)
    return sorted_values[rank]


def _latency_histogram(values: list[float]) -> list[dict]:
    counts = [0] * (len(_LATENCY_EDGES_MS) + 1)
    for value in values:
        for i, edge in enumerate(_LATENCY_EDGES_MS):
            if value < edge:
                counts[i] += 1
                break
        else:
            counts[-1] += 1
    labels = []
    lower = 0
    for edge in _LATENCY_EDGES_MS:
        labels.append(f"{lower}-{edge} ms")
        lower = edge
    labels.append(f"{_LATENCY_EDGES_MS[-1]}+ ms")
    return [{"label": label, "count": count} for label, count in zip(labels, counts)]


def _confidence_histogram(values: list[float]) -> list[dict]:
    counts = [0] * 10
    for value in values:
        bin_index = min(9, max(0, int(value * 10)))
        counts[bin_index] += 1
    return [
        {"lo": round(i / 10, 1), "hi": round((i + 1) / 10, 1), "count": count}
        for i, count in enumerate(counts)
    ]


def aggregate_log(path: Path, *, days: int = 30, max_lines: int = _MAX_LINES) -> dict:
    """Aggregate the question log for the admin analytics endpoint."""
    flags = {"truncated": False}
    total = 0
    declined_total = 0
    cache_hits = 0
    latencies: list[float] = []
    confidences: list[float] = []
    daily: Counter[str] = Counter()
    declined_counts: Counter[str] = Counter()
    declined_display: dict[str, str] = {}
    classifications: Counter[str] = Counter()
    programs: Counter[str] = Counter()

    today = datetime.now(UTC).date()
    window = [(today - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    window_set = set(window)

    for entry in _iter_log(path, max_lines, flags):
        total += 1
        if entry.get("cache_hit"):
            cache_hits += 1
        latency = entry.get("latency_ms")
        if isinstance(latency, int | float):
            latencies.append(float(latency))
        confidence = entry.get("confidence")
        if isinstance(confidence, int | float):
            confidences.append(float(confidence))
        day = str(entry.get("ts", ""))[:10]
        if day in window_set:
            daily[day] += 1
        classifications[str(entry.get("classification") or "unknown")] += 1
        programs[str(entry.get("program") or "none")] += 1
        if entry.get("declined"):
            declined_total += 1
            question = str(entry.get("question", ""))
            key = _normalize_question(question)
            if key:
                declined_counts[key] += 1
                declined_display.setdefault(key, question.strip())

    latencies.sort()
    return {
        "total": total,
        "truncated": flags["truncated"],
        "declined_total": declined_total,
        "cache_hit_rate": round(cache_hits / total, 3) if total else None,
        "latency": {
            "p50": _percentile(latencies, 0.50),
            "p90": _percentile(latencies, 0.90),
            "histogram": _latency_histogram(latencies),
        },
        "confidence_histogram": _confidence_histogram(confidences),
        "daily": [{"date": day, "count": daily.get(day, 0)} for day in window],
        "top_declined": [
            {"question": declined_display[key], "count": count}
            for key, count in declined_counts.most_common(10)
        ],
        "classifications": [
            {"name": name, "count": count} for name, count in classifications.most_common()
        ],
        "programs": [{"name": name, "count": count} for name, count in programs.most_common()],
    }


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            logger.warning("analytics_bad_line", line=line[:80])
    return entries
