"""Hybrid retrieval pipeline: embed → search (dense+sparse) → rerank."""

from __future__ import annotations

import structlog
from attrs import define

from grad_assistant.core.models import RetrievalResult
from grad_assistant.core.protocols import Embedder, Reranker, VectorStore
from grad_assistant.retrieval.cache_policy import extract_program

logger = structlog.get_logger()

# The cross-encoder scores lexical relevance and has no program awareness, so
# "letters of recommendation" from the wrong program can outrank the right
# page. When the query names a program, boost chunks that mention it.
_PROGRAM_TERMS: dict[str, tuple[list[str], list[str]]] = {
    "cs_phd": (["computer science", "computing sciences"], ["ph.d", "phd", "doctor of philosophy", "doctoral"]),
    "cs_ms": (["computer science", "computing sciences"], ["m.s.", "master"]),
    "psych_phd": (["psychology"], ["ph.d", "phd", "doctor of philosophy", "doctoral"]),
    "psych_ms": (["psychology"], ["m.s.", "master"]),
    "mba": (["business administration", "mba"], []),
    "nursing_dnp": (["nursing"], ["dnp", "doctor of nursing"]),
    "nursing_phd": (["nursing"], ["ph.d", "phd", "doctor of philosophy", "doctoral"]),
    "education_phd": (["education"], ["ph.d", "phd", "ed.d", "doctorate", "doctoral"]),
}


def _program_boost(program: str | None, content: str) -> float:
    if not program or program not in _PROGRAM_TERMS:
        return 0.0
    subjects, degrees = _PROGRAM_TERMS[program]
    text = content.lower()
    if not any(s in text for s in subjects):
        return 0.0
    if degrees and any(d in text for d in degrees):
        return 2.5
    return 1.0


@define
class HybridRetriever:
    """Three-stage retrieval: dense+sparse hybrid search, then reranking.

    1. Embed the query (dense + sparse)
    2. Qdrant hybrid search with RRF fusion → top_k candidates
    3. Cross-encoder rerank → final top_n results
    """

    _embedder: Embedder
    _store: VectorStore
    _reranker: Reranker
    search_top_k: int = 20
    rerank_top_k: int = 5

    async def retrieve(self, query: str) -> list[RetrievalResult]:
        logger.info("retrieval_start", query=query[:100])

        # Stage 1: Embed the query
        dense_vector = self._embedder.embed_query(query)
        sparse_vector = None
        if hasattr(self._embedder, "embed_sparse_query"):
            sparse_vector = self._embedder.embed_sparse_query(query)

        # Stage 2: Hybrid search
        candidates = await self._store.search(
            query_dense=dense_vector,
            query_sparse=sparse_vector,
            top_k=self.search_top_k,
        )
        logger.info("retrieval_candidates", count=len(candidates))

        if not candidates:
            return []

        # Stage 3: Rerank the full pool, then apply the program boost
        results = self._reranker.rerank(query, candidates, top_k=len(candidates))
        program = extract_program(query)
        if program:
            boosted = 0
            for r in results:
                boost = _program_boost(program, r.chunk.content)
                if boost:
                    r.score += boost
                    boosted += 1
            results.sort(key=lambda r: r.score, reverse=True)
            logger.info("program_boost", program=program, boosted=boosted)

        results = results[: self.rerank_top_k]
        logger.info("retrieval_reranked", count=len(results))
        return results
