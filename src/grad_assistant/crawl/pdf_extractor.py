"""Extract text from PDF documents using PyMuPDF."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import structlog
from attrs import define

from grad_assistant.core.models import Document

logger = structlog.get_logger()


@define
class PDFExtractor:
    """Extracts text content from PDF files and produces Document objects."""

    async def load(self, pdf_paths: list[Path]) -> list[Document]:
        documents: list[Document] = []
        for path in pdf_paths:
            try:
                doc = self._extract_single(path)
                if doc:
                    documents.append(doc)
            except Exception:
                logger.exception("pdf_extraction_failed", path=str(path))
        logger.info("pdf_extraction_complete", total=len(documents))
        return documents

    def _extract_single(self, path: Path) -> Document | None:
        pdf = pymupdf.open(str(path))
        # [page_number, text] pairs so chunks can cite the exact bulletin page
        page_texts: list[list] = []

        for number, page in enumerate(pdf, 1):
            text = page.get_text("text")
            if text.strip():
                page_texts.append([number, text.strip()])

        pdf.close()

        if not page_texts:
            return None

        content = "\n\n---\n\n".join(text for _, text in page_texts)
        return Document(
            url=f"file://{path.resolve()}",
            title=path.stem.replace("_", " ").replace("-", " ").title(),
            content=content,
            content_type="application/pdf",
            metadata={
                "source_file": str(path),
                "page_count": len(page_texts),
                "page_texts": page_texts,
            },
        )
