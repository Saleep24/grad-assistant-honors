"""Qdrant-backed semantic Q→A cache.

Lives in its own collection (separate from the RAG corpus) to avoid mixing
question vectors with chunk vectors. Reuses the existing fastembed Embedder
and Qdrant client config so we never duplicate connection wiring.

Filters at lookup time on:
  - channel  (web only — email replies are personalised, never cached)
  - program  (hard filter — "GRE requirement?" embeds the same across CS PhD
              and MBA but the answers diverge)
  - expires_at > now  (TTL enforcement — Qdrant has no native TTL)

Cosine *distance* threshold is the gate; the LLM judge runs after a hit.
"""

from __future__ import annotations

import re
import uuid

import structlog
from attrs import define, field
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchAny,
    MatchValue,
    PointIdsList,
    PointStruct,
    Range,
    VectorParams,
)

from grad_assistant.config import Settings
from grad_assistant.core.models import CacheEntry, CacheHit
from grad_assistant.core.protocols import Embedder
from grad_assistant.retrieval.cache_policy import now_seconds

logger = structlog.get_logger()

# Sentinel stored when an entry has no specific program — lets us use a
# MatchValue equality filter and avoid Qdrant's missing-field semantics.
_NO_PROGRAM = "__none__"


@define
class QdrantSemanticCache:
    """Stores cached Q→A pairs in Qdrant with cosine-distance retrieval."""

    _settings: Settings
    _embedder: Embedder
    _client: AsyncQdrantClient = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._client = AsyncQdrantClient(
            host=self._settings.qdrant_host,
            port=self._settings.qdrant_port,
            api_key=self._settings.qdrant_api_key,
            https=bool(self._settings.qdrant_api_key),
        )

    @property
    def collection(self) -> str:
        return self._settings.cache_collection

    async def ensure_ready(self) -> None:
        existing = {c.name for c in (await self._client.get_collections()).collections}
        if self.collection in existing:
            return
        await self._client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(
                size=self._embedder.dimension, distance=Distance.COSINE
            ),
        )
        logger.info("cache_collection_created", name=self.collection)

    async def clear(self) -> None:
        await self._client.delete_collection(self.collection)
        await self.ensure_ready()
        logger.info("cache_cleared", name=self.collection)

    async def lookup(
        self, query: str, *, channel: str, program: str | None
    ) -> CacheHit | None:
        vector = self._embedder.embed_query(query)
        program_key = program or _NO_PROGRAM

        flt = Filter(
            must=[
                FieldCondition(key="channel", match=MatchValue(value=channel)),
                FieldCondition(key="program", match=MatchValue(value=program_key)),
                FieldCondition(key="expires_at", range=Range(gt=now_seconds())),
            ]
        )

        results = await self._client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=flt,
            limit=1,
            with_payload=True,
        )
        if not results.points:
            return None

        point = results.points[0]
        # Qdrant returns cosine *similarity* in `score` (range -1..1, higher
        # is better). Convert to cosine *distance* in 0..2.
        similarity = point.score or 0.0
        distance = 1.0 - similarity
        if distance > self._settings.cache_distance_threshold:
            logger.info(
                "cache_miss_distance",
                distance=round(distance, 4),
                threshold=self._settings.cache_distance_threshold,
            )
            return None

        entry = CacheEntry.model_validate(_decode_payload(point.payload or {}))
        return CacheHit(entry=entry, distance=distance, point_id=str(point.id))

    async def store(self, entry: CacheEntry) -> None:
        vector = self._embedder.embed_query(entry.question)
        # Deterministic id: re-answering the same question overwrites its
        # entry instead of accumulating duplicates.
        point = PointStruct(
            id=_entry_point_id(entry),
            vector=vector,
            payload=_encode_payload(entry),
        )
        await self._client.upsert(collection_name=self.collection, points=[point])
        logger.info(
            "cache_stored",
            ttl_class=entry.ttl_class,
            program=entry.program,
            confidence=round(entry.confidence, 2),
        )

    async def evict_points(self, point_ids: list[str]) -> None:
        if not point_ids:
            return
        await self._client.delete(
            collection_name=self.collection,
            points_selector=PointIdsList(points=point_ids),
        )
        logger.info("cache_evicted_points", count=len(point_ids))

    async def evict_by_chunk_ids(self, chunk_ids: list[str]) -> None:
        """Drop entries whose retrieval_signature contains any of these chunks.

        Call after re-ingesting documents — answers grounded in the old chunks
        are no longer trustworthy.
        """
        if not chunk_ids:
            return
        flt = Filter(
            must=[
                FieldCondition(
                    key="retrieval_signature",
                    match=MatchAny(any=chunk_ids),
                )
            ]
        )
        await self._client.delete(
            collection_name=self.collection,
            points_selector=FilterSelector(filter=flt),
        )
        logger.info("cache_evicted_by_chunks", chunk_ids=len(chunk_ids))


def _entry_point_id(entry: CacheEntry) -> str:
    normalized = re.sub(r"\s+", " ", entry.question.strip().lower())
    seed = f"{entry.channel}|{entry.program or _NO_PROGRAM}|{normalized}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _encode_payload(entry: CacheEntry) -> dict:
    """Translate model → Qdrant payload, normalising the program field."""
    payload = entry.model_dump()
    payload["program"] = entry.program or _NO_PROGRAM
    return payload


def _decode_payload(payload: dict) -> dict:
    """Reverse of `_encode_payload` — restore None for the no-program sentinel."""
    decoded = dict(payload)
    if decoded.get("program") == _NO_PROGRAM:
        decoded["program"] = None
    return decoded
