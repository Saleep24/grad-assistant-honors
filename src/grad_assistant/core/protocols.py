"""Protocols (interfaces) for all pluggable components.

Every concrete implementation must satisfy one of these protocols.
Depend on these — never on concrete classes — to keep the system open for extension.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from grad_assistant.core.models import Chunk, Document, RetrievalResult


@runtime_checkable
class LLMProvider(Protocol):
    """Generates text from a prompt. Provider-agnostic."""

    async def generate(self, prompt: str, system: str = "") -> str: ...

    async def generate_structured(
        self, prompt: str, system: str = "", response_format: dict | None = None
    ) -> str: ...


@runtime_checkable
class Embedder(Protocol):
    """Produces vector embeddings from text."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...

    @property
    def dimension(self) -> int: ...


@runtime_checkable
class VectorStore(Protocol):
    """Stores and retrieves vector embeddings with metadata."""

    async def upsert(self, chunks: list[Chunk], dense: list[list[float]], sparse: list[dict] | None = None) -> None: ...

    async def search(
        self,
        query_dense: list[float],
        query_sparse: dict | None = None,
        top_k: int = 20,
    ) -> list[RetrievalResult]: ...

    async def ensure_collection(self) -> None: ...


@runtime_checkable
class Reranker(Protocol):
    """Re-scores retrieval results for better precision."""

    def rerank(self, query: str, results: list[RetrievalResult], top_k: int = 5) -> list[RetrievalResult]: ...


@runtime_checkable
class Retriever(Protocol):
    """Retrieves relevant chunks for a query.

    Implementations: HybridRetriever (RAG over vector store),
    CAGRetriever (cache-augmented, no retrieval — returns full document).
    """

    async def retrieve(self, query: str) -> list[RetrievalResult]: ...


@runtime_checkable
class DocumentLoader(Protocol):
    """Loads raw documents from a source (web, PDF, etc.)."""

    async def load(self) -> list[Document]: ...
