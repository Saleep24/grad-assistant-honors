"""Local question analytics — one JSON line per answered question, no user identity."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import structlog

logger = structlog.get_logger()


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
