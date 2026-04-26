"""Embedding via fastembed — runs locally on CPU, no API dependency."""

from __future__ import annotations

import os
from pathlib import Path

from attrs import define, field
from fastembed import SparseTextEmbedding, TextEmbedding

from grad_assistant.config import Settings

# Durable cache location. Falls back to ~/.cache/fastembed locally; container
# deploys point FASTEMBED_CACHE_DIR at a persistent volume.
_CACHE_DIR = Path(os.environ.get("FASTEMBED_CACHE_DIR", Path.home() / ".cache" / "fastembed"))


@define
class FastEmbedEmbedder:
    """Produces dense and sparse embeddings using fastembed.

    Dense: Nomic Embed Text V1.5 (768-dim, runs on CPU)
    Sparse: SPLADE for keyword-aware sparse vectors

    Models cache to ~/.cache/fastembed (persistent across reboots).
    """

    _settings: Settings
    _dense_model: TextEmbedding = field(init=False)
    _sparse_model: SparseTextEmbedding = field(init=False)

    def __attrs_post_init__(self) -> None:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self._dense_model = TextEmbedding(
            model_name=self._settings.embedding_model,
            cache_dir=str(_CACHE_DIR),
        )
        self._sparse_model = SparseTextEmbedding(
            model_name="Qdrant/bm42-all-minilm-l6-v2-attentions",
            cache_dir=str(_CACHE_DIR),
        )

    def embed(self, texts: list[str], batch_size: int = 16) -> list[list[float]]:
        results: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            results.extend(e.tolist() for e in self._dense_model.embed(batch))
        return results

    def embed_query(self, text: str) -> list[float]:
        return list(self._dense_model.embed([text]))[0].tolist()

    def embed_sparse(self, texts: list[str], batch_size: int = 16) -> list[dict]:
        """Produce sparse vectors (indices + values) for hybrid search."""
        results: list[dict] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            for embedding in self._sparse_model.embed(batch):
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
