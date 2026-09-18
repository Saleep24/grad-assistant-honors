"""Semantic chunking with section awareness and configurable overlap."""

from __future__ import annotations

import re

from attrs import define

from grad_assistant.core.models import Chunk, Document


@define
class SemanticChunker:
    """Splits documents into chunks that respect section boundaries.

    Strategy:
    1. Split by markdown headers first (section-aware)
    2. If a section exceeds chunk_size, split by paragraphs
    3. If a paragraph exceeds chunk_size, split by sentences with overlap
    """

    chunk_size: int = 500
    chunk_overlap: int = 50

    def chunk_document(self, document: Document) -> list[Chunk]:
        page_texts = document.metadata.get("page_texts")
        if page_texts:
            return self._chunk_pages(document, page_texts)

        chunks: list[Chunk] = []
        for header, section_text in self._split_into_sections(document.content):
            chunks.extend(self._section_chunks(document, header, section_text))
        return chunks

    def _chunk_pages(self, document: Document, page_texts: list) -> list[Chunk]:
        """Chunk page by page so every chunk knows which page it came from."""
        chunks: list[Chunk] = []
        carry_header = ""

        for page_number, text in page_texts:
            for header, section_text in self._split_into_sections(text):
                # text before the first header continues the previous page's section
                effective = header or carry_header
                chunks.extend(
                    self._section_chunks(document, effective, section_text, page=page_number)
                )
                if header:
                    carry_header = header

        return chunks

    def _section_chunks(
        self, document: Document, header: str, section_text: str, page: int | None = None
    ) -> list[Chunk]:
        metadata = {
            "url": document.url,
            "title": document.title,
            "section": header,
        }
        if page is not None:
            metadata["page"] = page
        return [
            Chunk(
                document_id=document.id,
                content=text,
                metadata=dict(metadata),
                start_index=start,
                end_index=end,
            )
            for text, start, end in self._chunk_section(section_text, header)
        ]

    def chunk_documents(self, documents: list[Document]) -> list[Chunk]:
        chunks: list[Chunk] = []
        for doc in documents:
            chunks.extend(self.chunk_document(doc))
        return chunks

    def _split_into_sections(self, content: str) -> list[tuple[str, str]]:
        sections: list[tuple[str, str]] = []
        current_header = ""
        current_lines: list[str] = []

        for line in content.split("\n"):
            if re.match(r"^#{1,4}\s+", line):
                if current_lines:
                    sections.append((current_header, "\n".join(current_lines).strip()))
                current_header = re.sub(r"^#+\s*", "", line).strip()
                current_lines = []
            else:
                current_lines.append(line)

        if current_lines:
            sections.append((current_header, "\n".join(current_lines).strip()))

        return [(h, t) for h, t in sections if t]

    def _chunk_section(self, text: str, header: str) -> list[tuple[str, int, int]]:
        words = text.split()
        if len(words) <= self.chunk_size:
            return [(text, 0, len(text))]

        paragraphs = re.split(r"\n\s*\n", text)
        result: list[tuple[str, int, int]] = []
        current_words: list[str] = []
        current_start = 0

        for para in paragraphs:
            para_words = para.split()

            if len(current_words) + len(para_words) > self.chunk_size:
                if current_words:
                    chunk_text = " ".join(current_words)
                    result.append((chunk_text, current_start, current_start + len(chunk_text)))
                    overlap = self.chunk_overlap
                    overlap_words = current_words[-overlap:] if overlap else []
                    current_words = overlap_words + para_words
                    current_start = current_start + len(chunk_text) - len(" ".join(overlap_words))
                else:
                    result.extend(self._split_long_paragraph(para, current_start))
                    current_start += len(para)
                    current_words = []
            else:
                current_words.extend(para_words)

        if current_words:
            chunk_text = " ".join(current_words)
            result.append((chunk_text, current_start, current_start + len(chunk_text)))

        return result

    def _split_long_paragraph(self, text: str, offset: int) -> list[tuple[str, int, int]]:
        sentences = re.split(r"(?<=[.!?])\s+", text)
        result: list[tuple[str, int, int]] = []
        current: list[str] = []
        pos = offset

        for sentence in sentences:
            current.append(sentence)
            if len(" ".join(current).split()) >= self.chunk_size:
                chunk_text = " ".join(current)
                result.append((chunk_text, pos, pos + len(chunk_text)))
                pos += len(chunk_text) + 1
                current = []

        if current:
            chunk_text = " ".join(current)
            result.append((chunk_text, pos, pos + len(chunk_text)))

        return result
