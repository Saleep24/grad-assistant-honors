"""Cache-Augmented Retriever — loads a single document once, returns it on every query.

Implements the Retriever protocol so the agent can swap between RAG and CAG
with no code changes. For bounded, stable knowledge bases that fit in the LLM
context window (e.g., a graduate program bulletin PDF).
"""

from __future__ import annotations

from pathlib import Path

import structlog
from attrs import define, field

from grad_assistant.core.models import Chunk, RetrievalResult
from grad_assistant.crawl.pdf_extractor import PDFExtractor

logger = structlog.get_logger()


@define
class CAGRetriever:
    """Loads a single source document into memory and serves it whole on every query.

    No embeddings, no vector DB, no search — the agent's generate step receives
    the full document as context. Best for small, stable knowledge bases.
    """

    _source_path: Path
    _results: list[RetrievalResult] = field(init=False, factory=list)

    def __attrs_post_init__(self) -> None:
        self._load()

    def _load(self) -> None:
        path = Path(self._source_path)
        if not path.exists():
            raise FileNotFoundError(f"CAG source not found: {path}")

        if path.suffix.lower() == ".pdf":
            documents = self._load_pdf_sync(path)
        else:
            documents = [self._load_text(path)]

        self._results = [
            RetrievalResult(
                chunk=Chunk(
                    document_id=doc.id,
                    content=doc.content,
                    metadata={"url": doc.url, "title": doc.title},
                ),
                score=1.0,
                source="cag",
            )
            for doc in documents
        ]
        total_chars = sum(len(r.chunk.content) for r in self._results)
        logger.info("cag_loaded", source=str(path), documents=len(documents), chars=total_chars)

    def _load_pdf_sync(self, path: Path):
        import asyncio

        extractor = PDFExtractor()
        return asyncio.get_event_loop().run_until_complete(extractor.load([path]))

    def _load_text(self, path: Path):
        from grad_assistant.core.models import Document

        return Document(
            url=f"file://{path.resolve()}",
            title=path.stem.replace("_", " ").title(),
            content=path.read_text(),
            content_type="text/plain",
        )

    async def retrieve(self, query: str) -> list[RetrievalResult]:
        logger.info("cag_retrieve", query=query[:100], chunks=len(self._results))
        return self._results
