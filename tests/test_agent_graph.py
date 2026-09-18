"""Graph routing: the insufficient-context retry runs exactly once and terminates."""

from grad_assistant.agent.graph import build_graph
from grad_assistant.config import Settings
from grad_assistant.core.models import Chunk, RetrievalResult


class FakeLLM:
    def __init__(self, evaluate_verdict="INSUFFICIENT"):
        self.evaluate_verdict = evaluate_verdict

    async def generate(self, prompt: str, system: str = "") -> str:
        if "SIMPLE, MODERATE, or COMPLEX" in prompt:
            return "MODERATE"
        if "SUFFICIENT or INSUFFICIENT" in prompt:
            return self.evaluate_verdict
        return "The CS PhD requires 60 credit hours."

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str:
        return '{"is_faithful": true, "unsupported_claims": []}'


class FakeRetriever:
    def __init__(self):
        self.calls = 0

    async def retrieve(self, query: str):
        self.calls += 1
        chunk = Chunk(document_id="d1", content="Credit hour requirements for the PhD.")
        return [RetrievalResult(chunk=chunk, score=1.0)]


class FakeCache:
    async def ensure_ready(self):
        return None

    async def lookup(self, query, *, channel, program):
        return None

    async def store(self, entry):
        return None


class FakeJudge:
    async def confirm(self, question, hit):
        return False


async def test_insufficient_context_retries_once_and_terminates():
    retriever = FakeRetriever()
    agent = build_graph(
        FakeLLM("INSUFFICIENT"), retriever, FakeCache(), FakeJudge(), Settings(_env_file=None)
    )
    result = await agent.ainvoke({"question": "How many credit hours?", "retry_count": 0})
    assert retriever.calls == 2
    assert result["retry_count"] == 2
    assert result["is_sufficient"] is False
    assert result["answer"]


async def test_sufficient_context_does_not_retry():
    retriever = FakeRetriever()
    agent = build_graph(
        FakeLLM("SUFFICIENT"), retriever, FakeCache(), FakeJudge(), Settings(_env_file=None)
    )
    result = await agent.ainvoke({"question": "How many credit hours?", "retry_count": 0})
    assert retriever.calls == 1
    assert result["is_sufficient"] is True


async def test_insufficient_verdict_is_not_misread_as_sufficient():
    from grad_assistant.agent.nodes import make_evaluate_node

    evaluate = make_evaluate_node(FakeLLM("INSUFFICIENT"))
    out = await evaluate({"question": "q", "context": "some context", "retry_count": 0})
    assert out["is_sufficient"] is False
    assert out["retry_count"] == 1
