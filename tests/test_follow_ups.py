"""Follow-up suggestions: sentinel parsing, stream suppression, and gating."""

import json

from test_agent_graph import FakeCache, FakeJudge, FakeLLM, FakeRetriever
from test_streaming import _client, _events

from grad_assistant.agent.graph import build_graph
from grad_assistant.agent.nodes import (
    _CONTACT_FALLBACK,
    make_cache_lookup_node,
    make_fallback_node,
    make_generate_node,
    make_validate_node,
    split_follow_ups,
)
from grad_assistant.config import Settings
from grad_assistant.core.models import CacheEntry, CacheHit, ChatResponse

ANSWER = "The CS PhD requires 60 credit hours."
SENTINEL_LINE = "FOLLOW_UPS: What funding is available? | Who supervises the dissertation?"
QUESTION = "How many credit hours does the CS PhD require?"


# --- Sentinel parsing ---


def test_split_present():
    answer, follow_ups = split_follow_ups(f"{ANSWER}\n{SENTINEL_LINE}", question=QUESTION)
    assert answer == ANSWER
    assert follow_ups == ["What funding is available?", "Who supervises the dissertation?"]


def test_split_absent_means_no_suggestions():
    answer, follow_ups = split_follow_ups(f"  {ANSWER}\n", question=QUESTION)
    assert answer == ANSWER
    assert follow_ups == []


def test_split_malformed_items_dropped_and_capped():
    tail = " | ".join([
        "",
        "1. What funding is available?",
        "x" * 120,
        QUESTION,
        "What funding is available?",
        "Who supervises the dissertation?",
        "Is a thesis required?",
        "Can I study part time?",
    ])
    answer, follow_ups = split_follow_ups(f"{ANSWER}\nFOLLOW_UPS: {tail}", question=QUESTION)
    assert answer == ANSWER
    assert follow_ups == [
        "What funding is available?",
        "Who supervises the dissertation?",
        "Is a thesis required?",
    ]


def test_split_sentinel_with_empty_tail_is_not_an_error():
    answer, follow_ups = split_follow_ups(f"{ANSWER}\nFOLLOW_UPS: ")
    assert answer == ANSWER
    assert follow_ups == []


def test_split_drops_prose_after_sentinel_line():
    tail = "FOLLOW_UPS: Is a thesis required? | Who advises?\nNote: these are suggestions."
    text = f"{ANSWER}\n{tail}"
    answer, follow_ups = split_follow_ups(text, question=QUESTION)
    assert answer == ANSWER
    assert follow_ups == ["Is a thesis required?", "Who advises?"]


def test_split_parses_case_and_spacing_variants():
    for marker in ["Follow_ups:", "follow_ups:", "FOLLOW_UPS :", "FOLLOW_UPS  :"]:
        answer, follow_ups = split_follow_ups(f"{ANSWER}\n{marker} Is a thesis required?")
        assert answer == ANSWER, marker
        assert follow_ups == ["Is a thesis required?"], marker


def test_split_ignores_mid_line_mention():
    text = "The line FOLLOW_UPS: is a sentinel."
    answer, follow_ups = split_follow_ups(text)
    assert answer == text
    assert follow_ups == []


# --- Generate node ---


class SentinelLLM(FakeLLM):
    def __init__(self, evaluate_verdict="SUFFICIENT"):
        super().__init__(evaluate_verdict)
        self.prompts = []

    async def generate(self, prompt: str, system: str = "") -> str:
        self.prompts.append(prompt)
        if "SIMPLE, MODERATE, or COMPLEX" in prompt:
            return "MODERATE"
        if "SUFFICIENT or INSUFFICIENT" in prompt:
            return self.evaluate_verdict
        return f"{ANSWER}\n{SENTINEL_LINE}"


class SentinelStreamLLM(SentinelLLM):
    async def generate_stream(self, prompt: str, system: str = ""):
        self.prompts.append(prompt)
        chunks = [ANSWER, "\nFOLLOW", "_UPS: What fundi", "ng is available? | Who supervises?"]
        for token in chunks:
            yield token


def _state(**extra):
    return {"question": QUESTION, "context": "Credit hour rules for the PhD.", **extra}


async def test_generate_parses_and_strips_follow_ups():
    generate = make_generate_node(SentinelLLM())
    out = await generate(_state())
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == [
        "What funding is available?",
        "Who supervises the dissertation?",
    ]


async def test_generate_web_prompt_carries_grounded_instruction():
    llm = SentinelLLM()
    await make_generate_node(llm)(_state())
    assert "FOLLOW_UPS:" in llm.prompts[-1]
    assert "answerable from the context" in llm.prompts[-1]


async def test_generate_email_prompt_untouched_and_no_follow_ups():
    llm = SentinelLLM()
    out = await make_generate_node(llm)(_state(channel="email"))
    assert "FOLLOW_UPS" not in llm.prompts[-1]
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == []


async def test_generate_decline_has_no_follow_ups():
    out = await make_generate_node(SentinelLLM())({"question": QUESTION, "context": ""})
    assert out["answer"] == _CONTACT_FALLBACK
    assert out["follow_ups"] == []


async def test_stream_suppresses_sentinel_split_across_chunks():
    events = []
    generate = make_generate_node(SentinelStreamLLM())
    out = await generate(_state(event_sink=lambda k, p: events.append((k, p))))
    streamed = "".join(p for k, p in events if k == "token")
    assert "FOLLOW" not in streamed
    assert streamed.strip() == ANSWER
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == ["What funding is available?", "Who supervises?"]


async def test_stream_suppresses_case_and_spacing_variant_across_chunks():
    class VariantStreamLLM(FakeLLM):
        async def generate_stream(self, prompt: str, system: str = ""):
            for token in [ANSWER, "\nfollow", "_ups ", ": What funding is available?"]:
                yield token

    events = []
    generate = make_generate_node(VariantStreamLLM())
    out = await generate(_state(event_sink=lambda k, p: events.append((k, p))))
    streamed = "".join(p for k, p in events if k == "token")
    assert "follow" not in streamed.lower()
    assert streamed.strip() == ANSWER
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == ["What funding is available?"]


async def test_stream_without_sentinel_flushes_full_answer():
    class PlainStreamLLM(FakeLLM):
        async def generate_stream(self, prompt: str, system: str = ""):
            for token in ["The CS PhD ", "requires 60 ", "credit hours."]:
                yield token

    events = []
    generate = make_generate_node(PlainStreamLLM())
    out = await generate(_state(event_sink=lambda k, p: events.append((k, p))))
    assert "".join(p for k, p in events if k == "token") == ANSWER
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == []


# --- Validate node sees the answer without the follow-ups section ---


class CapturingValidateLLM(FakeLLM):
    def __init__(self):
        super().__init__()
        self.validate_prompts = []

    async def generate_structured(self, prompt, system="", response_format=None):
        self.validate_prompts.append(prompt)
        return '{"is_faithful": true, "unsupported_claims": []}'


async def test_validate_strips_follow_ups_before_judging():
    llm = CapturingValidateLLM()
    out = await make_validate_node(llm)(_state(answer=f"{ANSWER}\n{SENTINEL_LINE}"))
    assert out["is_faithful"] is True
    assert "FOLLOW_UPS" not in llm.validate_prompts[-1]
    assert "What funding is available?" not in llm.validate_prompts[-1]
    assert ANSWER in llm.validate_prompts[-1]


# --- Fallback answers carry no follow-ups ---


async def test_fallback_clears_follow_ups():
    out = await make_fallback_node(FakeLLM())(_state(answer="bad draft"))
    assert out["follow_ups"] == []


async def test_fallback_rechecks_stripped_answer():
    class SentinelFallbackLLM(FakeLLM):
        def __init__(self):
            super().__init__()
            self.validate_prompts = []

        async def generate(self, prompt: str, system: str = "") -> str:
            return f"{ANSWER}\n{SENTINEL_LINE}"

        async def generate_structured(self, prompt, system="", response_format=None):
            self.validate_prompts.append(prompt)
            return '{"is_faithful": true, "unsupported_claims": []}'

    llm = SentinelFallbackLLM()
    out = await make_fallback_node(llm)(_state(answer="bad draft"))
    assert out["answer"] == ANSWER
    assert out["follow_ups"] == []
    assert "FOLLOW_UPS" not in llm.validate_prompts[-1]
    assert ANSWER in llm.validate_prompts[-1]


async def test_fallback_decline_clears_follow_ups():
    class UnfaithfulLLM(FakeLLM):
        async def generate_structured(self, prompt, system="", response_format=None):
            return '{"is_faithful": false, "unsupported_claims": ["x"]}'

    out = await make_fallback_node(UnfaithfulLLM())(_state(answer="bad draft"))
    assert out["answer"] == _CONTACT_FALLBACK
    assert out["follow_ups"] == []


# --- Cache: hits return none, stored entries carry none ---


class HitCache(FakeCache):
    async def lookup(self, query, *, channel, program):
        entry = CacheEntry(question=query, answer="Cached answer.", confidence=0.9)
        return CacheHit(entry=entry, distance=0.01)


class YesJudge:
    async def is_match(self, question, cached_question, cached_answer):
        return True


async def test_cache_hit_returns_no_follow_ups():
    node = make_cache_lookup_node(HitCache(), YesJudge(), Settings(_env_file=None))
    out = await node({"question": QUESTION, "channel": "web"})
    assert out["cached"] is True
    assert out["follow_ups"] == []


class RecordingCache(FakeCache):
    def __init__(self):
        self.stored = []

    async def store(self, entry):
        self.stored.append(entry)


async def test_graph_cache_write_stores_answer_without_follow_ups():
    cache = RecordingCache()
    settings = Settings(_env_file=None, cache_min_confidence_to_write=0.5)
    agent = build_graph(SentinelLLM(), FakeRetriever(), cache, FakeJudge(), settings)
    result = await agent.ainvoke({"question": QUESTION, "retry_count": 0})
    assert result["answer"] == ANSWER
    assert result["follow_ups"] == [
        "What funding is available?",
        "Who supervises the dissertation?",
    ]
    assert len(cache.stored) == 1
    assert "FOLLOW_UPS" not in cache.stored[0].answer
    assert "follow_ups" not in type(cache.stored[0]).model_fields


# --- API surface ---


def test_chat_response_defaults_to_no_follow_ups():
    assert ChatResponse(answer="hi").follow_ups == []


class FollowUpAgent:
    async def ainvoke(self, state):
        sink = state["event_sink"]
        sink("token", "Hello world.")
        return {
            "answer": "Hello world.",
            "follow_ups": ["What about funding?"],
            "sources": [],
            "confidence": 0.85,
            "is_faithful": True,
            "results": [],
        }


def test_stream_final_event_carries_follow_ups(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, FollowUpAgent())
    with client:
        with client.stream(
            "POST", "/api/chat/stream", json={"message": "How many credit hours?"}
        ) as resp:
            events = _events("".join(resp.iter_text()))
    final = dict(events)["final"]
    assert final["follow_ups"] == ["What about funding?"]
    body = json.dumps(final)
    assert "follow_ups" in body
