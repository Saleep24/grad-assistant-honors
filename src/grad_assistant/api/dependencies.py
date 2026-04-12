"""Dependency injection — wires up all components from config.

Single source of truth for constructing the object graph.
FastAPI endpoints receive fully-constructed dependencies via Depends().
"""

from __future__ import annotations

from functools import lru_cache

from grad_assistant.agent.graph import build_graph
from grad_assistant.config import Settings, get_settings
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore
from grad_assistant.llm import LiteLLMProvider
from grad_assistant.retrieval.cache import ResponseCache
from grad_assistant.retrieval.hybrid import HybridRetriever
from grad_assistant.retrieval.reranker import CrossEncoderReranker


@lru_cache
def get_llm() -> LiteLLMProvider:
    return LiteLLMProvider(get_settings())


@lru_cache
def get_embedder() -> FastEmbedEmbedder:
    return FastEmbedEmbedder(get_settings())


@lru_cache
def get_store() -> QdrantStore:
    embedder = get_embedder()
    return QdrantStore(get_settings(), dimension=embedder.dimension)


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker(get_settings())


@lru_cache
def get_retriever() -> HybridRetriever:
    return HybridRetriever(
        embedder=get_embedder(),
        store=get_store(),
        reranker=get_reranker(),
    )


@lru_cache
def get_cache() -> ResponseCache:
    settings = get_settings()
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
    )
