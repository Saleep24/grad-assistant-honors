"""API routes — chat, health, admin endpoints."""

from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException

from grad_assistant.api.dependencies import get_agent, get_semantic_cache, get_store
from grad_assistant.core.models import ChatRequest, ChatResponse

logger = structlog.get_logger()

router = APIRouter()


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    agent = get_agent()

    try:
        result = await agent.ainvoke({"question": request.message, "retry_count": 0})
    except Exception:
        logger.exception("agent_invocation_failed", question=request.message[:100])
        raise HTTPException(status_code=500, detail="Failed to process your question.")

    return ChatResponse(
        answer=result.get("answer", "I was unable to generate an answer."),
        sources=result.get("sources", []),
        confidence=result.get("confidence", 0.0),
        conversation_id=request.conversation_id or "",
    )


@router.post("/admin/ensure-collection")
async def ensure_collection():
    store = get_store()
    await store.ensure_collection()
    return {"status": "collection_ready"}


@router.post("/admin/ensure-cache")
async def ensure_cache():
    cache = get_semantic_cache()
    await cache.ensure_ready()
    return {"status": "cache_ready"}
