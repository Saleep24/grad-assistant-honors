"""Cross-encoder reranker using sentence-transformers."""

from __future__ import annotations

from attrs import define, field
from sentence_transformers import CrossEncoder

from grad_assistant.config import Settings
from grad_assistant.core.models import RetrievalResult


@define
class CrossEncoderReranker:
    """Reranks retrieval candidates using a cross-encoder model.

    Uses ms-marco-MiniLM (66MB) — fast on CPU, strong reranking quality.
    Operates on a small candidate set (top-20 from hybrid search → top-5).
    """

    _settings: Settings
    _model: CrossEncoder = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._model = CrossEncoder(self._settings.reranker_model)

    def rerank(
        self, query: str, results: list[RetrievalResult], top_k: int = 5
    ) -> list[RetrievalResult]:
        if not results:
            return []

        pairs = [(query, r.chunk.enriched_content) for r in results]
        scores = self._model.predict(pairs)

        for result, score in zip(results, scores):
            result.score = float(score)

        ranked = sorted(results, key=lambda r: r.score, reverse=True)
        return ranked[:top_k]
