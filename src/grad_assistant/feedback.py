"""Answer feedback: a bounded registry of recent answers plus a local JSONL log."""

from __future__ import annotations

import json
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import structlog

logger = structlog.get_logger()


class AnswerRegistry:
    """Remembers recent answers so feedback is tied to what was actually said."""

    def __init__(self, max_answers: int = 500):
        self.max_answers = max_answers
        self._answers: OrderedDict[str, dict] = OrderedDict()

    def register(self, record: dict) -> str:
        answer_id = uuid4().hex
        self._answers[answer_id] = record
        while len(self._answers) > self.max_answers:
            self._answers.popitem(last=False)
        return answer_id

    def get(self, answer_id: str) -> dict | None:
        return self._answers.get(answer_id)


class FeedbackLog:
    def __init__(self, path: Path):
        self.path = path

    def record(self, entry: dict) -> None:
        entry = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **entry}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            logger.exception("feedback_write_failed", path=str(self.path))
