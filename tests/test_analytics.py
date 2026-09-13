"""Question log round trip, decline detection, and summary output."""

from pathlib import Path

from scripts_importer import load_script

from grad_assistant.agent.nodes import _CONTACT_FALLBACK, is_decline
from grad_assistant.analytics import QuestionLog, read_log

summary = load_script("analytics_summary")


def _record(log: QuestionLog, question: str, **overrides) -> None:
    fields = dict(
        question=question,
        classification="SIMPLE",
        program=None,
        confidence=0.9,
        latency_ms=1200.0,
        cache_hit=False,
        declined=False,
    )
    fields.update(overrides)
    log.record(**fields)


def test_round_trip(tmp_path: Path):
    log = QuestionLog(tmp_path / "nested" / "questions.jsonl")
    _record(log, "How do I apply?", cache_hit=True)
    entries = read_log(log.path)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["question"] == "How do I apply?"
    assert entry["cache_hit"] is True
    assert entry["declined"] is False
    assert "ts" in entry


def test_read_log_missing_file(tmp_path: Path):
    assert read_log(tmp_path / "absent.jsonl") == []


def test_read_log_skips_bad_lines(tmp_path: Path):
    path = tmp_path / "questions.jsonl"
    path.write_text('{"question": "ok"}\nnot json\n', encoding="utf-8")
    assert read_log(path) == [{"question": "ok"}]


def test_is_decline():
    assert is_decline(_CONTACT_FALLBACK)
    assert is_decline("  " + _CONTACT_FALLBACK)
    assert not is_decline("The CS PhD requires 60 credit hours.")


def test_summary(tmp_path: Path):
    log = QuestionLog(tmp_path / "questions.jsonl")
    _record(log, "How do I apply?", cache_hit=True)
    _record(log, "how do i apply")
    _record(
        log,
        "Is there a nursing DNP?",
        classification="MODERATE",
        program="nursing_dnp",
        confidence=0.0,
        declined=True,
    )
    text = summary.summarize(read_log(log.path))
    assert "Questions: 3" in text
    assert "Declined: 1 (33%)" in text
    assert "Cache hits: 1 (33%)" in text
    assert "nursing_dnp: 1" in text
    assert "1x is there a nursing dnp" in text
    assert "2x (1 cache hits) how do i apply" in text


def test_summary_empty():
    assert summary.summarize([]) == "No analytics recorded yet."


def test_chat_route_records(monkeypatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    from grad_assistant.api import routes
    from grad_assistant.api.app import create_app

    log_path = tmp_path / "questions.jsonl"
    monkeypatch.setenv("CACHE_ENABLED", "false")
    monkeypatch.setenv("ANALYTICS_PATH", str(log_path))

    class FakeAgent:
        async def ainvoke(self, state):
            return {
                "answer": "42 credit hours.",
                "sources": [],
                "confidence": 0.9,
                "classification": "SIMPLE",
                "cached": True,
                "program": "cs_ms",
            }

    monkeypatch.setattr(routes, "get_agent", lambda: FakeAgent())
    routes.get_question_log.cache_clear()

    with TestClient(create_app()) as client:
        response = client.post("/api/chat", json={"message": "How many hours?"})
    routes.get_question_log.cache_clear()

    assert response.status_code == 200
    entries = read_log(log_path)
    assert len(entries) == 1
    assert entries[0]["question"] == "How many hours?"
    assert entries[0]["cache_hit"] is True
    assert entries[0]["classification"] == "SIMPLE"
    assert entries[0]["latency_ms"] >= 0
