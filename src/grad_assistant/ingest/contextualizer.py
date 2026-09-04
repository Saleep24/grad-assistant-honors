"""Contextual enrichment — prepend chunk-level context via LLM.

Implements Anthropic's contextual retrieval technique:
each chunk gets a preamble describing where it came from and what it covers.
"""

from __future__ import annotations

import structlog
from attrs import define

from grad_assistant.core.models import Chunk
from grad_assistant.core.protocols import LLMProvider

logger = structlog.get_logger()

_CONTEXT_PROMPT = """You are processing a chunk from a university website for a \
graduate admissions chatbot.

Document title: {title}
Section: {section}
Source URL: {url}

Here is the chunk:
---
{content}
---

Write a brief (2-3 sentence) context preamble for this chunk. The preamble should:
1. State which page/document this is from
2. Describe what specific topic or information this chunk covers
3. Mention the program or department if applicable

Write ONLY the preamble, nothing else."""


@define
class ChunkContextualizer:
    """Enriches chunks with LLM-generated context preambles.

    This is a batch operation run during ingestion, not at query time.
    Can be skipped if LLM is unavailable — chunks will still work without context.
    """

    _llm: LLMProvider

    async def contextualize(self, chunks: list[Chunk]) -> list[Chunk]:
        enriched: list[Chunk] = []

        for i, chunk in enumerate(chunks):
            try:
                prompt = _CONTEXT_PROMPT.format(
                    title=chunk.metadata.get("title", "Unknown"),
                    section=chunk.metadata.get("section", "General"),
                    url=chunk.metadata.get("url", ""),
                    content=chunk.content[:1500],
                )
                context = await self._llm.generate(prompt)
                chunk.context = context.strip()
            except Exception:
                logger.warning("contextualization_failed", chunk_id=chunk.id, index=i)

            enriched.append(chunk)

            if (i + 1) % 25 == 0:
                logger.info("contextualization_progress", completed=i + 1, total=len(chunks))

        logger.info("contextualization_complete", total=len(enriched))
        return enriched
