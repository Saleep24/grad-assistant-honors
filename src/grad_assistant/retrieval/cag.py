"""Cache-Augmented Retriever — loads a single document once, returns it on every query.

Implements the Retriever protocol so the agent can swap between RAG and CAG
with no code changes. For bounded, stable knowledge bases that fit in the LLM
context window (e.g., a graduate program bulletin PDF).
"""

from __future__ import annotations

from pathlib import Path

import pymupdf
import structlog
from attrs import define, field

from grad_assistant.core.models import Chunk, Document, RetrievalResult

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

        document = self._load_pdf(path) if path.suffix.lower() == ".pdf" else self._load_text(path)

        self._results = [
            RetrievalResult(
                chunk=Chunk(
                    document_id=document.id,
                    content=document.content,
                    metadata={"url": document.url, "title": document.title},
                ),
                score=1.0,
                source="cag",
            )
        ]
        logger.info("cag_loaded", source=str(path), chars=len(document.content))

    def _load_pdf(self, path: Path) -> Document:
        pdf = pymupdf.open(str(path))
        pages = [page.get_text("text").strip() for page in pdf]
        pdf.close()
        content = "\n\n---\n\n".join(p for p in pages if p)
        return Document(
            url=f"file://{path.resolve()}",
            title=path.stem.replace("_", " ").replace("-", " ").title(),
            content=content,
            content_type="application/pdf",
            metadata={"source_file": str(path), "page_count": len(pages)},
        )

    def _load_text(self, path: Path) -> Document:
        return Document(
            url=f"file://{path.resolve()}",
            title=path.stem.replace("_", " ").title(),
            content=path.read_text(),
            content_type="text/plain",
        )

    async def retrieve(self, query: str) -> list[RetrievalResult]:
        logger.info("cag_retrieve", query=query[:100], chunks=len(self._results))
        return self._results
