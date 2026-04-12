"""Cache-Augmented Generation — fast path for stable, frequently asked content."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from attrs import Factory, define, field

from grad_assistant.core.protocols import Embedder


@define
class ResponseCache:
    """In-memory cache of pre-computed Q&A pairs with vector similarity matching.

    For stable content (FAQ pages, degree requirements, deadlines) that rarely changes.
    Avoids the full retrieval + rerank pipeline for common questions.
    """

    _embedder: Embedder
    threshold: float = 0.85
    _entries: list[dict] = Factory(list)
    _vectors: list[list[float]] = Factory(list)

    def load_from_file(self, path: Path) -> None:
        if not path.exists():
            return
        data = json.loads(path.read_text())
        self._entries = data
        questions = [e["question"] for e in data]
        if questions:
            self._vectors = self._embedder.embed(questions)

    def add_entry(self, question: str, answer: str, sources: list[str] | None = None) -> None:
        self._entries.append({
            "question": question,
            "answer": answer,
            "sources": sources or [],
        })
        self._vectors.append(self._embedder.embed_query(question))

    def lookup(self, query: str) -> dict | None:
        """Return cached answer if query matches above threshold, else None."""
        if not self._vectors:
            return None

        query_vec = np.array(self._embedder.embed_query(query))
        cache_vecs = np.array(self._vectors)

        similarities = cache_vecs @ query_vec / (
            np.linalg.norm(cache_vecs, axis=1) * np.linalg.norm(query_vec) + 1e-9
        )

        best_idx = int(np.argmax(similarities))
        best_score = float(similarities[best_idx])

        if best_score >= self.threshold:
            return {**self._entries[best_idx], "confidence": best_score}

        return None

    def save_to_file(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._entries, indent=2))
