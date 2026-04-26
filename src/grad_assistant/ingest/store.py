"""Qdrant vector store — handles dense + sparse upsert and collection management."""

from __future__ import annotations

import uuid

import structlog
from attrs import define, field
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    Fusion,
    FusionQuery,
    PointStruct,
    Prefetch,
    SparseIndexParams,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from grad_assistant.config import Settings
from grad_assistant.core.models import Chunk, RetrievalResult

logger = structlog.get_logger()


@define
class QdrantStore:
    """Qdrant-backed vector store with native hybrid search support.

    Stores both dense (Nomic) and sparse (SPLADE) vectors in the same collection.
    """

    _settings: Settings
    _dimension: int = 768
    _client: AsyncQdrantClient = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._client = AsyncQdrantClient(
            host=self._settings.qdrant_host,
            port=self._settings.qdrant_port,
            api_key=self._settings.qdrant_api_key,
            https=bool(self._settings.qdrant_api_key),  # use HTTPS when API key set (Qdrant Cloud)
        )

    @property
    def collection(self) -> str:
        return self._settings.qdrant_collection

    async def ensure_collection(self) -> None:
        collections = await self._client.get_collections()
        existing = [c.name for c in collections.collections]

        if self.collection in existing:
            logger.info("collection_exists", name=self.collection)
            return

        await self._client.create_collection(
            collection_name=self.collection,
            vectors_config={
                "dense": VectorParams(size=self._dimension, distance=Distance.COSINE),
            },
            sparse_vectors_config={
                "sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False)),
            },
        )
        logger.info("collection_created", name=self.collection)

    async def upsert(
        self,
        chunks: list[Chunk],
        dense: list[list[float]],
        sparse: list[dict] | None = None,
    ) -> None:
        points: list[PointStruct] = []

        for i, chunk in enumerate(chunks):
            vectors: dict = {"dense": dense[i]}

            if sparse and i < len(sparse):
                vectors["sparse"] = SparseVector(
                    indices=sparse[i]["indices"],
                    values=sparse[i]["values"],
                )

            points.append(
                PointStruct(
                    id=str(uuid.UUID(chunk.id)),
                    vector=vectors,
                    payload={
                        "chunk_id": chunk.id,
                        "document_id": chunk.document_id,
                        "content": chunk.enriched_content,
                        "raw_content": chunk.content,
                        "context": chunk.context,
                        **chunk.metadata,
                    },
                )
            )

        batch_size = 100
        for start in range(0, len(points), batch_size):
            batch = points[start : start + batch_size]
            await self._client.upsert(collection_name=self.collection, points=batch)
            logger.info("upserted_batch", start=start, size=len(batch))

    async def search(
        self,
        query_dense: list[float],
        query_sparse: dict | None = None,
        top_k: int = 20,
    ) -> list[RetrievalResult]:
        prefetches = [
            Prefetch(query=query_dense, using="dense", limit=top_k),
        ]

        if query_sparse:
            prefetches.append(
                Prefetch(
                    query=SparseVector(
                        indices=query_sparse["indices"],
                        values=query_sparse["values"],
                    ),
                    using="sparse",
                    limit=top_k,
                ),
            )

        results = await self._client.query_points(
            collection_name=self.collection,
            prefetch=prefetches,
            query=FusionQuery(fusion=Fusion.RRF),
            limit=top_k,
        )

        retrieval_results: list[RetrievalResult] = []
        for point in results.points:
            payload = point.payload or {}
            chunk = Chunk(
                id=payload.get("chunk_id", ""),
                document_id=payload.get("document_id", ""),
                content=payload.get("raw_content", ""),
                context=payload.get("context", ""),
                metadata={
                    k: v
                    for k, v in payload.items()
                    if k not in {"chunk_id", "document_id", "content", "raw_content", "context"}
                },
            )
            retrieval_results.append(
                RetrievalResult(chunk=chunk, score=point.score or 0.0, source="hybrid")
            )

        return retrieval_results

    async def close(self) -> None:
        await self._client.close()
