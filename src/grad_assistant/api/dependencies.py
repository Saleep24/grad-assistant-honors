"""Dependency injection — wires up all components from config.

Single source of truth for constructing the object graph.
Retrieval mode (RAG vs CAG) is selected via config.
"""

from __future__ import annotations

from functools import lru_cache

from grad_assistant.agent.graph import build_graph
from grad_assistant.config import get_settings
from grad_assistant.core.protocols import LLMProvider, Retriever
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore
from grad_assistant.llm import LiteLLMProvider
from grad_assistant.providers.meta_llama import MetaLlamaProvider
from grad_assistant.retrieval.cache import ResponseCache
from grad_assistant.retrieval.cag import CAGRetriever
from grad_assistant.retrieval.hybrid import HybridRetriever
from grad_assistant.retrieval.reranker import CrossEncoderReranker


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
def get_cache() -> ResponseCache:
    settings = get_settings()
    # CAG mode doesn't need a response cache — the whole document is already in context
    if settings.retrieval_mode.lower() == "cag":
        return ResponseCache(embedder=_NoOpEmbedder())
    cache = ResponseCache(embedder=get_embedder())
    cache_file = settings.processed_dir / "cache.json"
    cache.load_from_file(cache_file)
    return cache


@lru_cache
def get_agent():
    return build_graph(
        llm=get_llm(),
        retriever=get_retriever(),
        cache=get_cache(),
        canonical_source_url=get_settings().canonical_source_url,
    )


class _NoOpEmbedder:
    """Stub embedder for CAG mode where ResponseCache is never consulted."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.0]

    @property
    def dimension(self) -> int:
        return 1
