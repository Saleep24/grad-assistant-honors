"""Node functions for the LangGraph CRAG agent.

Each function represents a step in the agent graph. They operate on a shared
TypedDict state and return partial state updates.
"""

from __future__ import annotations

from typing import Any

import structlog

from grad_assistant.agent.prompts import (
    CLASSIFY_PROMPT,
    EMAIL_SYSTEM_PROMPT,
    EVALUATE_PROMPT,
    GENERATE_PROMPT,
    SYSTEM_PROMPT,
    VALIDATE_PROMPT,
)
from grad_assistant.core.models import RetrievalResult
from grad_assistant.core.protocols import LLMProvider, Retriever
from grad_assistant.retrieval.cache import ResponseCache

logger = structlog.get_logger()


# --- State definition ---

from typing import TypedDict


class AgentState(TypedDict, total=False):
    question: str
    classification: str  # SIMPLE, MODERATE, COMPLEX
    channel: str         # "web" (default) or "email" — selects tone/format
    results: list[RetrievalResult]
    context: str
    answer: str
    sources: list[str]
    is_sufficient: bool
    is_faithful: bool
    retry_count: int
    confidence: float
    cached: bool


_SYSTEM_PROMPTS = {
    "web": SYSTEM_PROMPT,
    "email": EMAIL_SYSTEM_PROMPT,
}


def _system_prompt_for(state: AgentState) -> str:
    return _SYSTEM_PROMPTS.get(state.get("channel", "web"), SYSTEM_PROMPT)


# --- Node factories ---
# Each factory takes dependencies and returns a node function.
# This keeps nodes testable and decoupled from global state.


def make_classify_node(llm: LLMProvider):
    async def classify(state: AgentState) -> dict[str, Any]:
        question = state["question"]
        prompt = CLASSIFY_PROMPT.format(question=question)
        response = await llm.generate(prompt)
        classification = response.strip().upper()

        if classification not in {"SIMPLE", "MODERATE", "COMPLEX"}:
            classification = "MODERATE"  # safe default

        logger.info("classified", question=question[:80], classification=classification)
        return {"classification": classification}

    return classify


def make_cache_lookup_node(cache: ResponseCache):
    async def cache_lookup(state: AgentState) -> dict[str, Any]:
        result = cache.lookup(state["question"])
        if result:
            logger.info("cache_hit", confidence=result["confidence"])
            return {
                "answer": result["answer"],
                "sources": result.get("sources", []),
                "confidence": result["confidence"],
                "cached": True,
            }
        return {"cached": False}

    return cache_lookup


def make_retrieve_node(retriever: Retriever, canonical_source_url: str = ""):
    async def retrieve(state: AgentState) -> dict[str, Any]:
        results = await retriever.retrieve(state["question"])

        context_parts = []
        sources = []
        for r in results:
            context_parts.append(r.chunk.enriched_content)
            url = r.chunk.metadata.get("url", "")
            # Rewrite local file URLs to the canonical public URL for citation
            if canonical_source_url and url.startswith("file://"):
                url = canonical_source_url
            if url and url not in sources:
                sources.append(url)

        context = "\n\n---\n\n".join(context_parts)
        return {"results": results, "context": context, "sources": sources}

    return retrieve


def make_evaluate_node(llm: LLMProvider):
    async def evaluate(state: AgentState) -> dict[str, Any]:
        if not state.get("context"):
            return {"is_sufficient": False}

        prompt = EVALUATE_PROMPT.format(
            question=state["question"],
            context=state["context"],
        )
        response = await llm.generate(prompt)
        is_sufficient = "SUFFICIENT" in response.upper()

        logger.info("evaluated", is_sufficient=is_sufficient)
        return {"is_sufficient": is_sufficient}

    return evaluate


def _initial_confidence(state: AgentState) -> float:
    """Compute a meaningful base confidence from the pipeline signals so far.

    Components (additive, capped at 1.0):
      - 0.40 baseline if there's any context to work with
      - +0.20 if evaluate said SUFFICIENT
      - +0.15 boost from retrieval quality (top reranker score normalised)
    """
    if not state.get("context"):
        return 0.0

    score = 0.40
    if state.get("is_sufficient"):
        score += 0.20

    # Reranker scores from CrossEncoderReranker are typically -10..+10. Anything
    # ≥ 5 is a strong match. Use the top result as a quality proxy.
    results = state.get("results") or []
    if results:
        top_score = max(r.score for r in results)
        if top_score >= 5.0:
            score += 0.15
        elif top_score >= 2.0:
            score += 0.10
        elif top_score >= 0.0:
            score += 0.05

    return min(score, 1.0)


def make_generate_node(llm: LLMProvider):
    async def generate(state: AgentState) -> dict[str, Any]:
        context = state.get("context", "")

        if not context:
            answer = (
                "I don't have enough information to answer that question accurately. "
                "Please contact the USM Graduate School directly for assistance:\n"
                "- Email: graduatestudies@usm.edu\n"
                "- Phone: (601) 266-4369"
            )
            return {"answer": answer, "confidence": 0.0}

        prompt = GENERATE_PROMPT.format(
            question=state["question"],
            context=context,
        )
        answer = await llm.generate(prompt, system=_system_prompt_for(state))
        return {"answer": answer.strip(), "confidence": _initial_confidence(state)}

    return generate


def make_validate_node(llm: LLMProvider):
    async def validate(state: AgentState) -> dict[str, Any]:
        if state.get("cached"):
            return {"is_faithful": True}

        context = state.get("context", "")
        answer = state.get("answer", "")

        if not context or not answer:
            return {"is_faithful": False}

        prompt = VALIDATE_PROMPT.format(
            question=state["question"],
            context=context,
            answer=answer,
        )
        response = await llm.generate(prompt)
        is_faithful = "FAITHFUL" in response.upper()

        # Apply faithfulness as a final adjustment to the confidence score.
        current = state.get("confidence", 0.0)
        if is_faithful:
            new_confidence = min(current + 0.10, 0.95)
        else:
            new_confidence = max(current - 0.20, 0.30)

        logger.info(
            "validated",
            is_faithful=is_faithful,
            confidence_before=round(current, 2),
            confidence_after=round(new_confidence, 2),
        )
        return {"is_faithful": is_faithful, "confidence": new_confidence}

    return validate


def make_fallback_node(llm: LLMProvider):
    """Regenerate with stricter grounding after validation failure."""

    async def fallback(state: AgentState) -> dict[str, Any]:
        context = state.get("context", "")
        strict_prompt = (
            f"The previous answer may have contained unsupported claims. "
            f"Answer this question using ONLY the exact information in the context below. "
            f"If the context doesn't contain the answer, say so.\n\n"
            f"Question: {state['question']}\n\n"
            f"Context:\n{context}"
        )
        answer = await llm.generate(strict_prompt, system=_system_prompt_for(state))
        return {"answer": answer.strip(), "is_faithful": True, "confidence": 0.6}

    return fallback
