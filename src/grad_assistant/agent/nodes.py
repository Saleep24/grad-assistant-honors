"""Node functions for the LangGraph CRAG agent.

Each function represents a step in the agent graph. They operate on a shared
TypedDict state and return partial state updates.
"""

from __future__ import annotations

import re
from typing import Any, TypedDict

import structlog

from grad_assistant.agent.prompts import (
    CITE_MARKERS_INSTRUCTION,
    CLASSIFY_PROMPT,
    EMAIL_SYSTEM_PROMPT,
    EVALUATE_PROMPT,
    FOLLOW_UPS_INSTRUCTION,
    GENERATE_PROMPT,
    SYSTEM_PROMPT,
    VALIDATE_PROMPT,
)
from grad_assistant.config import Settings
from grad_assistant.core.llm_json import parse_llm_json
from grad_assistant.core.models import CacheEntry, RetrievalResult
from grad_assistant.core.protocols import CacheJudge, LLMProvider, Retriever, SemanticCache
from grad_assistant.retrieval.cache_policy import (
    classify_ttl,
    extract_program,
    is_cacheable,
    now_seconds,
    ttl_seconds,
)
from grad_assistant.retrieval.programs import PROGRAM_PAGE_URLS, chunk_matches_program

logger = structlog.get_logger()


# --- State definition ---


class AgentState(TypedDict, total=False):
    question: str
    classification: str  # SIMPLE, MODERATE, COMPLEX
    channel: str         # "web" (default) or "email" — selects tone/format
    results: list[RetrievalResult]
    context: str
    answer: str
    follow_ups: list[str]
    sources: list[str]
    is_sufficient: bool
    is_faithful: bool
    misattributed_markers: list[int]  # marker numbers stripped for wrong placement
    retry_count: int
    confidence: float
    cached: bool
    cache_point_id: str | None  # cache entry that answered, for feedback flagging
    program: str | None  # extracted program slug (e.g. "cs_phd") or None
    ttl_class: str       # "stable" | "semi" | "volatile" — set by cache_lookup
    event_sink: Any      # optional callable(kind, payload) for streaming progress


_SYSTEM_PROMPTS = {
    "web": SYSTEM_PROMPT,
    "email": EMAIL_SYSTEM_PROMPT,
}


def _emit(state: AgentState, kind: str, payload: str) -> None:
    """Best-effort progress event for streaming clients; never breaks the pipeline."""
    sink = state.get("event_sink")
    if sink is None:
        return
    try:
        sink(kind, payload)
    except Exception:
        logger.warning("event_sink_failed", kind=kind)


def _system_prompt_for(state: AgentState) -> str:
    return _SYSTEM_PROMPTS.get(state.get("channel", "web"), SYSTEM_PROMPT)


_FOLLOW_UPS_SENTINEL = "FOLLOW_UPS:"
_FOLLOW_UPS_RE = re.compile(r"(?mi)^[ \t]*FOLLOW_UPS[ \t]{0,3}:")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_FOLLOW_UP_MAX_LEN = 90


def _normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip("?.!").lower()


def split_follow_ups(text: str, question: str = "") -> tuple[str, list[str]]:
    """Split the trailing FOLLOW_UPS sentinel off an answer; no sentinel means no suggestions."""
    match = _FOLLOW_UPS_RE.search(text)
    if match is None:
        return text.strip(), []
    answer = text[: match.start()].strip()
    # Only the sentinel's own line is suggestions; later lines are dropped entirely
    tail = text[match.end():].split("\n", 1)[0]
    seen = {_normalize_question(question)} if question.strip() else set()
    follow_ups: list[str] = []
    for raw in tail.split("|"):
        item = _LIST_MARKER_RE.sub("", raw).strip()
        key = _normalize_question(item)
        if not item or len(item) > _FOLLOW_UP_MAX_LEN or not key or key in seen:
            continue
        seen.add(key)
        follow_ups.append(item)
        if len(follow_ups) == 3:
            break
    return answer, follow_ups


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


def make_cache_lookup_node(
    cache: SemanticCache,
    judge: CacheJudge,
    settings: Settings,
):
    """Cache read with two-stage gating: distance threshold → LLM-judged match.

    Always classifies the question (TTL class + program slug) so the result
    flows through state to the cache_write node — we don't recompute downstream.
    """

    async def cache_lookup(state: AgentState) -> dict[str, Any]:
        question = state["question"]
        channel = state.get("channel", "web")
        ttl_class = classify_ttl(question)
        program = extract_program(question)

        base: dict[str, Any] = {
            "ttl_class": ttl_class,
            "program": program,
            "cached": False,
        }

        min_len = settings.cache_min_query_length
        if not is_cacheable(question, channel, ttl_class, min_length=min_len):
            logger.info(
                "cache_skipped",
                reason="not_cacheable",
                ttl_class=ttl_class,
                channel=channel,
            )
            return base

        hit = await cache.lookup(question, channel=channel, program=program)
        if hit is None:
            return base

        if not await judge.is_match(question, hit.entry.question, hit.entry.answer):
            logger.info("cache_judge_rejected", distance=round(hit.distance, 4))
            # An exact-match rejection means the stored answer failed its own
            # question; keeping it would re-reject on every repeat forever.
            if hit.point_id and hit.distance < 0.01:
                await cache.evict_points([hit.point_id])
            return base

        logger.info(
            "cache_hit",
            distance=round(hit.distance, 4),
            ttl_class=ttl_class,
            program=program,
            confidence=hit.entry.confidence,
        )
        return {
            **base,
            "answer": hit.entry.answer,
            "follow_ups": [],
            "sources": hit.entry.sources,
            "confidence": hit.entry.confidence,
            "cached": True,
            "cache_point_id": hit.point_id,
        }

    return cache_lookup


def make_cache_write_node(cache: SemanticCache, settings: Settings):
    """Persist a freshly generated answer if it passed validation cleanly.

    Skips the write when:
      - the answer came from cache (already there)
      - validation failed
      - confidence is below the write threshold
      - the question class is not cacheable (volatile / email channel / too short)
    """

    async def cache_write(state: AgentState) -> dict[str, Any]:
        if state.get("cached"):
            return {}
        if not state.get("is_faithful"):
            return {}
        confidence = state.get("confidence", 0.0)
        if confidence < settings.cache_min_confidence_to_write:
            logger.info(
                "cache_skipped_write",
                reason="low_confidence",
                confidence=confidence,
            )
            return {}

        question = state["question"]
        channel = state.get("channel", "web")
        ttl_class = state.get("ttl_class") or classify_ttl(question)
        min_len = settings.cache_min_query_length
        if not is_cacheable(question, channel, ttl_class, min_length=min_len):
            return {}

        ttl = ttl_seconds(
            ttl_class,
            stable=settings.cache_ttl_stable,
            semi=settings.cache_ttl_semi,
        )
        if ttl <= 0:
            return {}

        signature = sorted({r.chunk.id for r in (state.get("results") or [])})
        now = now_seconds()
        entry = CacheEntry(
            question=question,
            answer=state.get("answer", ""),
            sources=state.get("sources", []),
            channel=channel,
            program=state.get("program"),
            retrieval_signature=signature,
            confidence=state.get("confidence", 0.0),
            ttl_class=ttl_class,
            created_at=now,
            expires_at=now + ttl,
        )
        await cache.store(entry)
        return {}

    return cache_write


def _labeled_passage(chunk, number: int | None = None) -> str:
    """Prefix a passage with its source number and scope so the generator can cite it."""
    label = " - ".join(
        p for p in (chunk.metadata.get("title"), chunk.metadata.get("section")) if p
    )
    page = chunk.metadata.get("page")
    if page:
        label = f"{label}, page {page}" if label else f"page {page}"
    tag = f"Source {number}" if number else "Source"
    if not label:
        return f"[{tag}]\n{chunk.enriched_content}" if number else chunk.enriched_content
    return f"[{tag}: {label}]\n{chunk.enriched_content}"


# Markers count only after start, whitespace, or a chained ]; (?!\() keeps markdown links
_MARKER_RE = re.compile(r"(?:[ \t]+|^|(?<=[\s\]]))\[(\d+)\](?!\()")


def strip_invalid_markers(answer: str, source_count: int) -> str:
    """Drop [n] citation markers whose n does not point at a returned source."""

    def _keep_or_drop(m: re.Match) -> str:
        return m.group(0) if 1 <= int(m.group(1)) <= source_count else ""

    return _MARKER_RE.sub(_keep_or_drop, answer)


def strip_markers(answer: str, numbers: set[int]) -> str:
    """Drop [n] citation markers whose n is in the given set."""
    if not numbers:
        return answer
    return _MARKER_RE.sub(
        lambda m: "" if int(m.group(1)) in numbers else m.group(0), answer
    )


def _misattributed_markers(verdict: dict | None, answer: str) -> list[int]:
    """Validator-flagged marker numbers present in the answer; malformed input flags nothing."""
    raw = (verdict or {}).get("misattributed_markers")
    if not isinstance(raw, list):
        return []
    present = {int(n) for n in _MARKER_RE.findall(answer)}
    flagged: set[int] = set()
    for item in raw:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number in present:
            flagged.add(number)
    return sorted(flagged)


def _allowed_marker_count(state: AgentState) -> int:
    """Web answers may cite up to len(sources); other channels carry no markers."""
    if state.get("channel", "web") != "web":
        return 0
    return len(state.get("sources") or [])


def make_retrieve_node(retriever: Retriever, canonical_source_url: str = ""):
    async def retrieve(state: AgentState) -> dict[str, Any]:
        _emit(state, "stage", "retrieving")
        results = await retriever.retrieve(state["question"])
        program = extract_program(state["question"])
        program_url = PROGRAM_PAGE_URLS.get(program) if program else None

        context_parts = []
        sources = []
        for r in results:
            url = r.chunk.metadata.get("url", "")
            # Chunks from live web pages cite their own URL. PDF chunks get
            # the program page when the question names one, else the
            # canonical catalog URL.
            if url.startswith("file://") or not url:
                if program_url and chunk_matches_program(program, r.chunk.content):
                    url = program_url
                elif canonical_source_url:
                    url = canonical_source_url
                    # gb-page fragment lets the UI cite the exact bulletin page
                    page = r.chunk.metadata.get("page")
                    if page:
                        url = f"{canonical_source_url}#gb-page={page}"
            number = None
            if url:
                if url not in sources:
                    sources.append(url)
                # Passages sharing a URL share the source number the UI shows
                number = sources.index(url) + 1
            context_parts.append(_labeled_passage(r.chunk, number))

        context = "\n\n---\n\n".join(context_parts)
        return {"results": results, "context": context, "sources": sources}

    return retrieve


def make_evaluate_node(llm: LLMProvider):
    async def evaluate(state: AgentState) -> dict[str, Any]:
        if not state.get("context"):
            return {"is_sufficient": False, "retry_count": state.get("retry_count", 0) + 1}

        _emit(state, "stage", "evaluating")
        prompt = EVALUATE_PROMPT.format(
            question=state["question"],
            context=state["context"],
        )
        response = await llm.generate(prompt)
        # INSUFFICIENT contains SUFFICIENT, so check the negative first
        verdict = response.upper()
        is_sufficient = "INSUFFICIENT" not in verdict and "SUFFICIENT" in verdict

        logger.info("evaluated", is_sufficient=is_sufficient)
        if not is_sufficient:
            return {"is_sufficient": False, "retry_count": state.get("retry_count", 0) + 1}
        return {"is_sufficient": True}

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
            return {"answer": _CONTACT_FALLBACK, "confidence": 0.0, "follow_ups": []}

        web = state.get("channel", "web") == "web"
        prompt = GENERATE_PROMPT.format(
            question=state["question"],
            context=context,
        )
        # Inline [n] markers and follow-ups are web-chat affordances; email stays plain
        if web:
            prompt += CITE_MARKERS_INSTRUCTION + FOLLOW_UPS_INSTRUCTION
        _emit(state, "stage", "generating")
        stream = getattr(llm, "generate_stream", None)
        if state.get("event_sink") and stream is not None:
            # Streamed tokens are a draft: validation still runs on the full text
            parts: list[str] = []
            emitted = 0
            suppressed = False
            # Hold back the marker plus tolerated whitespace so a sentinel split
            # across tokens never streams
            holdback = len(_FOLLOW_UPS_SENTINEL) + 5
            async for token in stream(prompt, system=_system_prompt_for(state)):
                parts.append(token)
                if suppressed:
                    continue
                text = "".join(parts)
                match = _FOLLOW_UPS_RE.search(text)
                safe_end = match.start() if match else len(text) - holdback
                suppressed = match is not None
                if safe_end > emitted:
                    _emit(state, "token", text[emitted:safe_end])
                    emitted = safe_end
            raw = "".join(parts)
            match = _FOLLOW_UPS_RE.search(raw)
            body_end = match.start() if match else len(raw)
            if body_end > emitted:
                _emit(state, "token", raw[emitted:body_end])
        else:
            raw = await llm.generate(prompt, system=_system_prompt_for(state))
        # Split follow-ups off first so marker stripping runs on the answer body
        answer, follow_ups = split_follow_ups(raw, question=state["question"])
        answer = strip_invalid_markers(answer, _allowed_marker_count(state))
        if not web or is_decline(answer):
            follow_ups = []
        return {
            "answer": answer,
            "follow_ups": follow_ups,
            "confidence": _initial_confidence(state),
        }

    return generate


VALIDATE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "faithfulness_verdict",
        "schema": {
            "type": "object",
            "properties": {
                "is_faithful": {"type": "boolean"},
                "unsupported_claims": {"type": "array", "items": {"type": "string"}},
                "misattributed_markers": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["is_faithful", "unsupported_claims", "misattributed_markers"],
        },
    },
}


def make_validate_node(llm: LLMProvider):
    async def validate(state: AgentState) -> dict[str, Any]:
        if state.get("cached"):
            return {"is_faithful": True}

        context = state.get("context", "")
        # Suggestions are not claims: judge the answer body without them
        answer, _ = split_follow_ups(state.get("answer", ""))

        if not context or not answer:
            return {"is_faithful": False}

        _emit(state, "stage", "validating")
        prompt = VALIDATE_PROMPT.format(
            question=state["question"],
            context=context,
            answer=answer,
        )
        response = await llm.generate_structured(
            prompt, response_format=VALIDATE_RESPONSE_FORMAT
        )
        verdict = parse_llm_json(response)
        updates: dict[str, Any] = {"misattributed_markers": []}
        if verdict is not None and isinstance(verdict.get("is_faithful"), bool):
            is_faithful = verdict["is_faithful"]
            unsupported = [str(c) for c in (verdict.get("unsupported_claims") or [])]
            misattributed = _misattributed_markers(verdict, answer)
            if misattributed:
                # Placement strips the marker only; is_faithful already judges the claim
                logger.warning("misattributed_markers_stripped", markers=misattributed)
                updates["answer"] = strip_markers(state.get("answer", ""), set(misattributed))
                updates["misattributed_markers"] = misattributed
        else:
            # Free-text fallback for providers without structured output.
            # Check UNFAITHFUL first: "FAITHFUL" is a substring of "UNFAITHFUL".
            is_faithful = "UNFAITHFUL" not in response.upper()
            unsupported = []
        if unsupported:
            logger.warning("unsupported_claims", count=len(unsupported), claims=unsupported[:3])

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
        return {"is_faithful": is_faithful, "confidence": new_confidence, **updates}

    return validate


_CONTACT_FALLBACK = (
    "I don't have enough information to answer that question accurately. "
    "Please contact the USM Graduate School directly for assistance:\n"
    "- Email: graduatestudies@usm.edu\n"
    "- Phone: (601) 266-4369"
)


def is_decline(answer: str) -> bool:
    return answer.strip().startswith(_CONTACT_FALLBACK[:60])


def make_fallback_node(llm: LLMProvider):
    """Regenerate with stricter grounding after validation failure."""

    async def fallback(state: AgentState) -> dict[str, Any]:
        _emit(state, "stage", "rechecking")
        context = state.get("context", "")
        strict_prompt = (
            f"The previous answer may have contained unsupported claims. "
            f"Answer this question using ONLY the exact information in the context below. "
            f"If the context doesn't contain the answer, say so.\n\n"
            f"Question: {state['question']}\n\n"
            f"Context:\n{context}"
        )
        raw = await llm.generate(strict_prompt, system=_system_prompt_for(state))
        # Strip any sentinel and invalid markers so the recheck judges the answer body only
        answer, _ = split_follow_ups(raw)
        answer = strip_invalid_markers(answer, _allowed_marker_count(state))

        # Re-check the regeneration instead of assuming stricter prompting worked.
        recheck = await llm.generate_structured(
            VALIDATE_PROMPT.format(question=state["question"], context=context, answer=answer),
            response_format=VALIDATE_RESPONSE_FORMAT,
        )
        verdict = parse_llm_json(recheck)
        if verdict is not None and isinstance(verdict.get("is_faithful"), bool):
            still_ok = verdict["is_faithful"]
        else:
            still_ok = "UNFAITHFUL" not in recheck.upper()
        misattributed = _misattributed_markers(verdict, answer)
        if misattributed:
            logger.warning("misattributed_markers_stripped", markers=misattributed)
            answer = strip_markers(answer, set(misattributed))

        if still_ok:
            return {
                "answer": answer,
                "is_faithful": True,
                "confidence": 0.6,
                "follow_ups": [],
                "misattributed_markers": misattributed,
            }

        logger.warning("fallback_still_unfaithful", question=state["question"][:80])
        return {
            "answer": _CONTACT_FALLBACK,
            "is_faithful": False,
            "confidence": 0.2,
            "follow_ups": [],
            "misattributed_markers": misattributed,
        }

    return fallback
