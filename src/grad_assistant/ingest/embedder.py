"""Embedding via fastembed — runs locally on CPU, no API dependency."""

from __future__ import annotations

from attrs import define, field
from fastembed import SparseTextEmbedding, TextEmbedding

from grad_assistant.config import Settings


@define
class FastEmbedEmbedder:
    """Produces dense and sparse embeddings using fastembed.

    Dense: Nomic Embed Text V1.5 (768-dim, runs on CPU)
    Sparse: SPLADE for keyword-aware sparse vectors
    """

    _settings: Settings
    _dense_model: TextEmbedding = field(init=False)
    _sparse_model: SparseTextEmbedding = field(init=False)

    def __attrs_post_init__(self) -> None:
        self._dense_model = TextEmbedding(model_name=self._settings.embedding_model)
        self._sparse_model = SparseTextEmbedding(model_name="Qdrant/bm42-all-minilm-l6-v2-attentions")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [e.tolist() for e in self._dense_model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return list(self._dense_model.embed([text]))[0].tolist()

    def embed_sparse(self, texts: list[str]) -> list[dict]:
        """Produce sparse vectors (indices + values) for hybrid search."""
        results = []
        for embedding in self._sparse_model.embed(texts):
            results.append({
                "indices": embedding.indices.tolist(),
                "values": embedding.values.tolist(),
            })
        return results

    def embed_sparse_query(self, text: str) -> dict:
        result = list(self._sparse_model.embed([text]))[0]
        return {
            "indices": result.indices.tolist(),
            "values": result.values.tolist(),
        }

    @property
    def dimension(self) -> int:
        return 768
