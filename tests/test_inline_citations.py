"""Inline [n] citation markers: source numbering, prompt plumbing, sanitation, placement audit."""

import json

from grad_assistant.agent.nodes import (
    make_fallback_node,
    make_generate_node,
    make_retrieve_node,
    make_validate_node,
    strip_invalid_markers,
    strip_markers,
)
from grad_assistant.agent.prompts import CITE_MARKERS_INSTRUCTION
from grad_assistant.core.models import Chunk, RetrievalResult

CANONICAL = "https://catalog.usm.edu/index.php?catoid=39"


class _Retriever:
    def __init__(self, chunks):
        self.chunks = chunks

    async def retrieve(self, query):
        return [RetrievalResult(chunk=c, score=1.0) for c in self.chunks]


class _RecordingLLM:
    def __init__(self, answer="ok"):
        self.answer = answer
        self.prompts = []

    async def generate(self, prompt: str, system: str = "") -> str:
        self.prompts.append(prompt)
        return self.answer

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str:
        return '{"is_faithful": true, "unsupported_claims": []}'


def _chunk(url, text, title=None):
    metadata = {"url": url}
    if title:
        metadata["title"] = title
    return Chunk(document_id="d1", content=text, metadata=metadata)


# --- Source numbering in passage labels ---


async def test_passages_numbered_by_deduped_source():
    chunks = [
        _chunk("https://www.usm.edu/a", "First passage.", title="Page A"),
        _chunk("https://www.usm.edu/b", "Second passage.", title="Page B"),
        _chunk("https://www.usm.edu/a", "Third passage, same page.", title="Page A"),
    ]
    retrieve = make_retrieve_node(_Retriever(chunks))
    out = await retrieve({"question": "q"})
    assert out["sources"] == ["https://www.usm.edu/a", "https://www.usm.edu/b"]
    parts = out["context"].split("\n\n---\n\n")
    assert parts[0].startswith("[Source 1: Page A]")
    assert parts[1].startswith("[Source 2: Page B]")
    assert parts[2].startswith("[Source 1: Page A]")


async def test_pdf_chunks_on_different_pages_get_different_numbers():
    chunks = [
        Chunk(document_id="d1", content="A.", metadata={"url": "file:///b.pdf", "page": 3}),
        Chunk(document_id="d1", content="B.", metadata={"url": "file:///b.pdf", "page": 9}),
    ]
    retrieve = make_retrieve_node(_Retriever(chunks), canonical_source_url=CANONICAL)
    out = await retrieve({"question": "q"})
    assert out["sources"] == [f"{CANONICAL}#gb-page=3", f"{CANONICAL}#gb-page=9"]
    parts = out["context"].split("\n\n---\n\n")
    assert parts[0].startswith("[Source 1: page 3]")
    assert parts[1].startswith("[Source 2: page 9]")


# --- Prompt plumbing ---


async def test_web_generate_prompt_carries_marker_instruction():
    llm = _RecordingLLM()
    generate = make_generate_node(llm)
    await generate({"question": "q", "context": "ctx", "sources": ["u"]})
    assert CITE_MARKERS_INSTRUCTION in llm.prompts[0]


async def test_email_generate_prompt_has_no_marker_instruction():
    llm = _RecordingLLM()
    generate = make_generate_node(llm)
    await generate({"question": "q", "context": "ctx", "sources": ["u"], "channel": "email"})
    assert CITE_MARKERS_INSTRUCTION not in llm.prompts[0]


# --- Sanitation ---


def test_strip_invalid_markers():
    assert strip_invalid_markers("Fee is $50 [1].", 2) == "Fee is $50 [1]."
    assert strip_invalid_markers("Fee is $50 [7].", 2) == "Fee is $50."
    assert strip_invalid_markers("Both [1][3] apply.", 2) == "Both [1] apply."
    assert strip_invalid_markers("Zero [0] is invalid.", 2) == "Zero is invalid."
    assert strip_invalid_markers("No markers here.", 0) == "No markers here."


def test_strip_keeps_markdown_links():
    text = "See [1](https://www.usm.edu/a) for details [9]."
    assert strip_invalid_markers(text, 0) == "See [1](https://www.usm.edu/a) for details."


def test_strip_never_joins_words():
    assert strip_invalid_markers("word[3]next", 0) == "word[3]next"
    assert strip_invalid_markers("[3] leads the line.", 0) == " leads the line."


async def test_generate_strips_out_of_range_markers():
    llm = _RecordingLLM(answer="The GPA is 3.0 [1]. The fee is $60 [5].")
    generate = make_generate_node(llm)
    out = await generate({"question": "q", "context": "ctx", "sources": ["u1", "u2"]})
    assert out["answer"] == "The GPA is 3.0 [1]. The fee is $60."


async def test_email_generation_strips_all_markers():
    llm = _RecordingLLM(answer="The GPA is 3.0 [1] and the fee is $60 [2].")
    generate = make_generate_node(llm)
    out = await generate(
        {"question": "q", "context": "ctx", "sources": ["u1", "u2"], "channel": "email"}
    )
    assert out["answer"] == "The GPA is 3.0 and the fee is $60."


async def test_fallback_strips_out_of_range_markers():
    llm = _RecordingLLM(answer="Only in context [2] and made up [8].")
    fallback = make_fallback_node(llm)
    out = await fallback({"question": "q", "context": "ctx", "sources": ["u1", "u2"]})
    assert out["answer"] == "Only in context [2] and made up."
    assert out["is_faithful"] is True


# --- Placement audit ---

_CLEAN = '{"is_faithful": true, "unsupported_claims": [], "misattributed_markers": []}'


class _VerdictLLM:
    def __init__(self, verdict=_CLEAN, answer="regenerated"):
        self.verdict = verdict
        self.answer = answer
        self.structured_calls = 0

    async def generate(self, prompt: str, system: str = "") -> str:
        return self.answer

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str:
        self.structured_calls += 1
        return self.verdict


def _verdict(markers) -> str:
    return json.dumps(
        {"is_faithful": True, "unsupported_claims": [], "misattributed_markers": markers}
    )


def test_strip_markers_by_number():
    assert strip_markers("A [1]. B [2].", {2}) == "A [1]. B."
    assert strip_markers("Both [1][2] apply.", {2}) == "Both [1] apply."
    assert strip_markers("A [1]. B [2].", set()) == "A [1]. B [2]."


async def test_validate_strips_misattributed_marker_and_stays_faithful():
    llm = _VerdictLLM(_verdict([2]))
    validate = make_validate_node(llm)
    state = {
        "question": "q",
        "context": "ctx",
        "answer": "The GPA is 3.0 [1]. The fee is $60 [2].",
        "sources": ["u1", "u2"],
    }
    out = await validate(state)
    assert out["answer"] == "The GPA is 3.0 [1]. The fee is $60."
    assert out["is_faithful"] is True
    assert out["misattributed_markers"] == [2]


async def test_validate_empty_or_missing_field_strips_nothing():
    for verdict in (_verdict([]), '{"is_faithful": true, "unsupported_claims": []}'):
        validate = make_validate_node(_VerdictLLM(verdict))
        out = await validate({"question": "q", "context": "ctx", "answer": "GPA is 3.0 [1]."})
        assert "answer" not in out
        assert out["misattributed_markers"] == []
        assert out["is_faithful"] is True


async def test_validate_tolerates_malformed_field():
    bad = '{"is_faithful": true, "unsupported_claims": [], "misattributed_markers": "x"}'
    validate = make_validate_node(_VerdictLLM(bad))
    out = await validate({"question": "q", "context": "ctx", "answer": "GPA is 3.0 [1]."})
    assert "answer" not in out
    assert out["misattributed_markers"] == []


async def test_validate_keeps_valid_entries_among_junk():
    llm = _VerdictLLM(_verdict([None, "x", "1", 1.0]))
    validate = make_validate_node(llm)
    out = await validate({"question": "q", "context": "ctx", "answer": "GPA is 3.0 [1] [2]."})
    assert out["answer"] == "GPA is 3.0 [2]."
    assert out["misattributed_markers"] == [1]


async def test_validate_ignores_marker_absent_from_answer():
    validate = make_validate_node(_VerdictLLM(_verdict([3])))
    out = await validate({"question": "q", "context": "ctx", "answer": "GPA is 3.0 [1]."})
    assert "answer" not in out
    assert out["misattributed_markers"] == []


async def test_validate_free_text_provider_skips_audit():
    validate = make_validate_node(_VerdictLLM("FAITHFUL, looks fine"))
    out = await validate({"question": "q", "context": "ctx", "answer": "GPA is 3.0 [1]."})
    assert out["is_faithful"] is True
    assert "answer" not in out
    assert out["misattributed_markers"] == []


async def test_validate_email_answer_unaffected():
    # Email answers carry no markers by the time validate runs
    validate = make_validate_node(_VerdictLLM(_verdict([1])))
    out = await validate(
        {"question": "q", "context": "ctx", "answer": "GPA is 3.0.", "channel": "email"}
    )
    assert "answer" not in out
    assert out["misattributed_markers"] == []


async def test_validate_cached_answers_skip_audit():
    llm = _VerdictLLM(_verdict([1]))
    validate = make_validate_node(llm)
    out = await validate({"question": "q", "context": "ctx", "answer": "A [1].", "cached": True})
    assert out == {"is_faithful": True}
    assert llm.structured_calls == 0


async def test_fallback_applies_placement_audit():
    llm = _VerdictLLM(_verdict([1]), answer="Fact A [1]. Fact B [2].")
    fallback = make_fallback_node(llm)
    out = await fallback({"question": "q", "context": "ctx", "sources": ["u1", "u2"]})
    assert out["answer"] == "Fact A. Fact B [2]."
    assert out["is_faithful"] is True
    assert out["misattributed_markers"] == [1]
