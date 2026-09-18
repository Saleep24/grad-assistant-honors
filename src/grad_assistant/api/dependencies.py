"""Dependency injection — wires up all components from config.

Single source of truth for constructing the object graph.
Retrieval mode (RAG vs CAG) is selected via config.
"""

from __future__ import annotations

import secrets
from functools import lru_cache

from fastapi import Header, HTTPException

from grad_assistant.agent.graph import build_graph
from grad_assistant.analytics import NoOpQuestionLog, QuestionLog
from grad_assistant.api.conversations import ConversationStore
from grad_assistant.config import get_settings
from grad_assistant.core.models import CacheEntry, CacheHit
from grad_assistant.core.protocols import CacheJudge, LLMProvider, Retriever, SemanticCache
from grad_assistant.feedback import AnswerRegistry, FeedbackLog
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore
from grad_assistant.llm import LiteLLMProvider
from grad_assistant.providers.meta_llama import MetaLlamaProvider
from grad_assistant.retrieval.cache_judge import LLMCacheJudge
from grad_assistant.retrieval.cag import CAGRetriever
from grad_assistant.retrieval.hybrid import HybridRetriever
from grad_assistant.retrieval.reranker import CrossEncoderReranker
from grad_assistant.retrieval.semantic_cache import QdrantSemanticCache


@lru_cache
def get_llm() -> LLMProvider:
    settings = get_settings()
    if settings.llm_model.startswith("meta/"):
        return MetaLlamaProvider(settings)
    return LiteLLMProvider(settings)


@lru_cache
def get_embedder() -> FastEmbedEmbedder:
    return FastEmbedEmbedder(get_settings())


@lru_cache
def get_store() -> QdrantStore:
    return QdrantStore(get_settings(), dimension=get_embedder().dimension)


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker(get_settings())


@lru_cache
def get_retriever() -> Retriever:
    settings = get_settings()
    if settings.retrieval_mode.lower() == "cag":
        return CAGRetriever(source_path=settings.cag_source_path)
    return HybridRetriever(
        embedder=get_embedder(),
        store=get_store(),
        reranker=get_reranker(),
    )


@lru_cache
def get_semantic_cache() -> SemanticCache:
    settings = get_settings()
    if not settings.cache_enabled:
        return _NoOpSemanticCache()
    return QdrantSemanticCache(settings=settings, embedder=get_embedder())


@lru_cache
def get_cache_judge() -> CacheJudge:
    return LLMCacheJudge(llm=get_llm())


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    token = get_settings().admin_token
    if not token:
        raise HTTPException(status_code=503, detail="Admin endpoints are disabled.")
    if not x_admin_token or not secrets.compare_digest(x_admin_token, token):
        raise HTTPException(status_code=401, detail="Invalid admin token.")


@lru_cache
def get_conversations() -> ConversationStore:
    return ConversationStore()


@lru_cache
def get_question_log() -> QuestionLog | NoOpQuestionLog:
    settings = get_settings()
    if not settings.analytics_enabled:
        return NoOpQuestionLog()
    return QuestionLog(settings.analytics_path)


@lru_cache
def get_answer_registry() -> AnswerRegistry:
    return AnswerRegistry()


@lru_cache
def get_feedback_log() -> FeedbackLog:
    return FeedbackLog(get_settings().feedback_path)


@lru_cache
def get_agent():
    settings = get_settings()
    return build_graph(
        llm=get_llm(),
        retriever=get_retriever(),
        cache=get_semantic_cache(),
        judge=get_cache_judge(),
        settings=settings,
        canonical_source_url=settings.canonical_source_url,
    )


class _NoOpSemanticCache:
    """Inert cache for when CACHE_ENABLED=false. Always misses, never stores."""

    async def ensure_ready(self) -> None:
        return None

    async def lookup(
        self, query: str, *, channel: str, program: str | None
    ) -> CacheHit | None:
        return None

    async def store(self, entry: CacheEntry) -> None:
        return None

    async def evict_by_chunk_ids(self, chunk_ids: list[str]) -> None:
        return None

    async def evict_points(self, point_ids: list[str]) -> None:
        return None
