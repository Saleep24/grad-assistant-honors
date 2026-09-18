"""Streaming: token events from the generate node and the SSE chat endpoint."""

import json

from fastapi.testclient import TestClient
from test_agent_graph import FakeCache, FakeJudge, FakeLLM, FakeRetriever

from grad_assistant.agent.graph import build_graph
from grad_assistant.api import routes
from grad_assistant.api.app import create_app
from grad_assistant.config import Settings


class FakeStreamLLM(FakeLLM):
    async def generate_stream(self, prompt: str, system: str = ""):
        for token in ["The CS PhD ", "requires 60 ", "credit hours."]:
            yield token


async def test_generate_node_streams_tokens_through_sink():
    events = []
    agent = build_graph(
        FakeStreamLLM("SUFFICIENT"), FakeRetriever(), FakeCache(), FakeJudge(),
        Settings(_env_file=None),
    )
    result = await agent.ainvoke({
        "question": "How many credit hours?",
        "retry_count": 0,
        "event_sink": lambda kind, payload: events.append((kind, payload)),
    })
    tokens = [p for k, p in events if k == "token"]
    stages = [p for k, p in events if k == "stage"]
    assert "".join(tokens) == "The CS PhD requires 60 credit hours."
    assert result["answer"] == "The CS PhD requires 60 credit hours."
    assert stages[0] == "retrieving"
    assert "generating" in stages
    assert "validating" in stages


async def test_generate_node_without_sink_uses_plain_generate():
    agent = build_graph(
        FakeStreamLLM("SUFFICIENT"), FakeRetriever(), FakeCache(), FakeJudge(),
        Settings(_env_file=None),
    )
    result = await agent.ainvoke({"question": "How many credit hours?", "retry_count": 0})
    assert result["answer"] == "The CS PhD requires 60 credit hours."


class FakeStreamingAgent:
    async def ainvoke(self, state):
        sink = state["event_sink"]
        sink("stage", "retrieving")
        sink("token", "Hello ")
        sink("token", "world.")
        return {
            "answer": "Hello world.",
            "sources": ["https://catalog.usm.edu/x"],
            "confidence": 0.85,
            "classification": "MODERATE",
            "is_faithful": True,
            "results": [],
        }


class FailingAgent:
    async def ainvoke(self, state):
        raise RuntimeError("boom")


def _client(monkeypatch, tmp_path, agent):
    monkeypatch.setenv("CACHE_ENABLED", "false")
    monkeypatch.setenv("ANALYTICS_PATH", str(tmp_path / "questions.jsonl"))
    monkeypatch.setenv("FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))
    monkeypatch.setattr(routes, "get_agent", lambda: agent)
    routes.get_question_log.cache_clear()
    routes.get_feedback_log.cache_clear()
    return TestClient(create_app())


def _events(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        event, data = "message", None
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        events.append((event, data))
    return events


def test_stream_endpoint_emits_tokens_then_final(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, FakeStreamingAgent())
    with client:
        with client.stream(
            "POST", "/api/chat/stream", json={"message": "How many credit hours?"}
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            events = _events("".join(resp.iter_text()))

    kinds = [k for k, _ in events]
    assert kinds == ["stage", "token", "token", "final"]
    final = events[-1][1]
    assert final["answer"] == "Hello world."
    assert final["confidence"] == 0.85
    assert final["validated"] is True
    assert final["answer_id"]
    assert final["conversation_id"]


def test_stream_endpoint_reports_agent_failure(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, FailingAgent())
    with client:
        with client.stream(
            "POST", "/api/chat/stream", json={"message": "How many credit hours?"}
        ) as resp:
            events = _events("".join(resp.iter_text()))
    assert events[-1][0] == "error"


def test_stream_endpoint_validates_message(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, FakeStreamingAgent())
    with client:
        resp = client.post("/api/chat/stream", json={"message": "   "})
    assert resp.status_code == 422


async def test_litellm_generate_stream(monkeypatch):
    from types import SimpleNamespace

    import litellm

    from grad_assistant.llm import LiteLLMProvider

    def chunk(text):
        return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])

    async def fake_stream():
        for piece in ["Hel", "lo", None]:
            yield chunk(piece)

    async def fake_acompletion(**kwargs):
        assert kwargs["stream"] is True
        return fake_stream()

    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    provider = LiteLLMProvider(Settings(_env_file=None))
    tokens = [t async for t in provider.generate_stream("prompt")]
    assert tokens == ["Hel", "lo"]
