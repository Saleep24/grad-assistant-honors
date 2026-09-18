"""Feedback registry, endpoint behavior, and cache flagging."""

from fastapi.testclient import TestClient

from grad_assistant.analytics import read_log
from grad_assistant.api import routes
from grad_assistant.api.app import create_app
from grad_assistant.core.models import Chunk, RetrievalResult
from grad_assistant.feedback import AnswerRegistry


def test_registry_round_trip_and_bound():
    registry = AnswerRegistry(max_answers=2)
    first = registry.register({"question": "q1"})
    registry.register({"question": "q2"})
    third = registry.register({"question": "q3"})
    assert registry.get(first) is None
    assert registry.get(third) == {"question": "q3"}
    assert registry.get("unknown") is None


class FakeAgent:
    def __init__(self, state):
        self.state = state

    async def ainvoke(self, _state):
        return self.state


class FakeCache:
    def __init__(self):
        self.evicted = []

    async def ensure_ready(self):
        return None

    async def evict_points(self, point_ids):
        self.evicted.extend(point_ids)


def _client(monkeypatch, tmp_path, agent_state):
    monkeypatch.setenv("CACHE_ENABLED", "false")
    monkeypatch.setenv("FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))
    monkeypatch.setenv("ANALYTICS_PATH", str(tmp_path / "questions.jsonl"))
    monkeypatch.setattr(routes, "get_agent", lambda: FakeAgent(agent_state))
    fake_cache = FakeCache()
    monkeypatch.setattr(routes, "get_semantic_cache", lambda: fake_cache)
    routes.get_feedback_log.cache_clear()
    routes.get_question_log.cache_clear()
    registry = AnswerRegistry()
    monkeypatch.setattr(routes, "get_answer_registry", lambda: registry)
    return TestClient(create_app()), fake_cache, tmp_path / "feedback.jsonl"


def _chunk_state(**overrides):
    chunk = Chunk(id="c1", document_id="d1", content="text")
    state = {
        "answer": "60 credit hours.",
        "sources": ["https://catalog.usm.edu/x"],
        "confidence": 0.85,
        "classification": "SIMPLE",
        "results": [RetrievalResult(chunk=chunk, score=1.0)],
    }
    state.update(overrides)
    return state


def test_feedback_recorded(monkeypatch, tmp_path):
    client, _cache, log_path = _client(monkeypatch, tmp_path, _chunk_state())
    with client:
        chat = client.post("/api/chat", json={"message": "How many hours?"})
        answer_id = chat.json()["answer_id"]
        assert answer_id
        resp = client.post("/api/feedback", json={"answer_id": answer_id, "verdict": "up"})
    assert resp.status_code == 200
    entries = read_log(log_path)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["verdict"] == "up"
    assert entry["question"] == "How many hours?"
    assert entry["answer"] == "60 credit hours."
    assert entry["chunk_ids"] == ["c1"]
    assert entry["confidence"] == 0.85
    assert entry["cache_flagged"] is False


def test_negative_feedback_on_cached_answer_evicts(monkeypatch, tmp_path):
    state = _chunk_state(cached=True, cache_point_id="p9", results=[])
    client, cache, log_path = _client(monkeypatch, tmp_path, state)
    with client:
        answer_id = client.post("/api/chat", json={"message": "Deadline?"}).json()["answer_id"]
        resp = client.post(
            "/api/feedback", json={"answer_id": answer_id, "verdict": "incorrect"}
        )
    assert resp.status_code == 200
    assert cache.evicted == ["p9"]
    assert read_log(log_path)[0]["cache_flagged"] is True


def test_feedback_unknown_answer_404(monkeypatch, tmp_path):
    client, _cache, _path = _client(monkeypatch, tmp_path, _chunk_state())
    with client:
        resp = client.post("/api/feedback", json={"answer_id": "nope", "verdict": "up"})
    assert resp.status_code == 404


def test_feedback_invalid_verdict_422(monkeypatch, tmp_path):
    client, _cache, _path = _client(monkeypatch, tmp_path, _chunk_state())
    with client:
        answer_id = client.post("/api/chat", json={"message": "Deadline?"}).json()["answer_id"]
        resp = client.post("/api/feedback", json={"answer_id": answer_id, "verdict": "meh"})
    assert resp.status_code == 422
