"""API routes — chat, health, admin endpoints."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from grad_assistant.agent.nodes import is_decline
from grad_assistant.agent.prompts import CONDENSE_PROMPT
from grad_assistant.analytics import aggregate_log
from grad_assistant.api.conversations import needs_rewrite
from grad_assistant.api.dependencies import (
    get_agent,
    get_answer_registry,
    get_conversations,
    get_feedback_log,
    get_llm,
    get_question_log,
    get_semantic_cache,
    get_store,
    require_admin,
)
from grad_assistant.config import get_settings
from grad_assistant.core.models import ChatRequest, ChatResponse, FeedbackRequest

logger = structlog.get_logger()

router = APIRouter()


async def _standalone_question(message: str, history: list[tuple[str, str]]) -> str:
    lines = []
    for q, a in history:
        lines.append(f"Student: {q}")
        lines.append(f"Assistant: {a[:300]}")
    prompt = CONDENSE_PROMPT.format(history="\n".join(lines), message=message)
    try:
        rewritten = (await get_llm().generate(prompt)).strip()
    except Exception:
        logger.exception("condense_failed")
        return message
    if not rewritten:
        return message
    if rewritten != message:
        logger.info("question_condensed", original=message[:80], rewritten=rewritten[:120])
    return rewritten


@router.get("/health")
async def health():
    return {"status": "ok"}


def _validate_message(message: str) -> None:
    max_length = get_settings().chat_max_message_length
    if not message.strip():
        raise HTTPException(status_code=422, detail="Message must not be empty.")
    if len(message) > max_length:
        raise HTTPException(
            status_code=413,
            detail=f"Message too long, limit is {max_length} characters.",
        )


async def _resolve_question(request: ChatRequest) -> tuple[str, str]:
    conversation_id = request.conversation_id or uuid4().hex
    history = get_conversations().history(conversation_id)
    question = request.message
    if history and needs_rewrite(request.message):
        question = await _standalone_question(request.message, history)
    return conversation_id, question


def _finalize_answer(
    conversation_id: str, user_message: str, question: str, result: dict, start: float
) -> ChatResponse:
    """Record the turn, analytics, and feedback registration for an agent result."""
    answer = result.get("answer", "I was unable to generate an answer.")
    get_conversations().append(conversation_id, user_message, answer)

    get_question_log().record(
        question=question,
        classification=result.get("classification"),
        program=result.get("program"),
        confidence=result.get("confidence", 0.0),
        latency_ms=(time.perf_counter() - start) * 1000,
        cache_hit=bool(result.get("cached")),
        declined=is_decline(answer),
    )

    answer_id = get_answer_registry().register({
        "question": question,
        "answer": answer,
        "chunk_ids": [r.chunk.id for r in (result.get("results") or [])],
        "sources": result.get("sources", []),
        "confidence": result.get("confidence", 0.0),
        "classification": result.get("classification"),
        "program": result.get("program"),
        "cached": bool(result.get("cached")),
        "cache_point_id": result.get("cache_point_id"),
    })

    return ChatResponse(
        answer=answer,
        follow_ups=result.get("follow_ups") or [],
        sources=result.get("sources", []),
        confidence=result.get("confidence", 0.0),
        conversation_id=conversation_id,
        answer_id=answer_id,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    _validate_message(request.message)
    agent = get_agent()
    conversation_id, question = await _resolve_question(request)

    start = time.perf_counter()
    try:
        result = await agent.ainvoke({"question": question, "retry_count": 0})
    except Exception:
        logger.exception("agent_invocation_failed", question=question[:100])
        raise HTTPException(status_code=500, detail="Failed to process your question.")

    return _finalize_answer(conversation_id, request.message, question, result, start)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    """Streamed chat: stage and draft-token events, then the validated final answer.

    Tokens stream as the draft generates; validation runs after generation, so
    the final event carries the authoritative answer and may replace the draft.
    """
    _validate_message(request.message)
    agent = get_agent()
    conversation_id, question = await _resolve_question(request)

    queue: asyncio.Queue = asyncio.Queue()

    def sink(kind: str, payload: str) -> None:
        queue.put_nowait((kind, payload))

    start = time.perf_counter()

    async def run_agent() -> None:
        try:
            result = await agent.ainvoke(
                {"question": question, "retry_count": 0, "event_sink": sink}
            )
            queue.put_nowait(("result", result))
        except Exception:
            logger.exception("agent_invocation_failed", question=question[:100])
            queue.put_nowait(("error", "Failed to process your question."))

    task = asyncio.create_task(run_agent())

    async def events():
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "stage":
                    yield _sse("stage", {"stage": payload})
                elif kind == "token":
                    yield _sse("token", {"text": payload})
                elif kind == "error":
                    yield _sse("error", {"detail": payload})
                    return
                else:
                    response = _finalize_answer(
                        conversation_id, request.message, question, payload, start
                    )
                    final = response.model_dump()
                    final["validated"] = bool(payload.get("is_faithful", True))
                    yield _sse("final", final)
                    return
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/feedback")
async def feedback(request: FeedbackRequest):
    record = get_answer_registry().get(request.answer_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Answer not found or expired.")

    cache_flagged = False
    if request.verdict != "up" and record.get("cache_point_id"):
        # A negative signal on a cached answer stops it from being served again
        await get_semantic_cache().evict_points([record["cache_point_id"]])
        cache_flagged = True

    get_feedback_log().record({
        "verdict": request.verdict,
        "comment": (request.comment or "").strip()[:500] or None,
        "cache_flagged": cache_flagged,
        **record,
    })
    logger.info("feedback_recorded", verdict=request.verdict, cache_flagged=cache_flagged)
    return {"status": "recorded"}


@router.get("/admin/analytics", dependencies=[Depends(require_admin)])
async def admin_analytics():
    return aggregate_log(get_settings().analytics_path)


@router.post("/admin/ensure-collection", dependencies=[Depends(require_admin)])
async def ensure_collection():
    store = get_store()
    await store.ensure_collection()
    return {"status": "collection_ready"}


@router.post("/admin/ensure-cache", dependencies=[Depends(require_admin)])
async def ensure_cache():
    cache = get_semantic_cache()
    await cache.ensure_ready()
    return {"status": "cache_ready"}
