#!/usr/bin/env python3
"""Fetch specific USM web pages and add them to the RAG corpus.

Usage:
    uv run python scripts/ingest_web_pages.py <url> [<url> ...]

Pages are fetched with crawl4ai (same engine as the original crawl), cleaned,
chunked, embedded, and upserted into the existing collection. Chunks keep the
live page URL, so citations link straight to usm.edu.
"""

import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
os.environ.setdefault("ROCR_VISIBLE_DEVICES", "-1")
os.environ.setdefault("HIP_VISIBLE_DEVICES", "-1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig

from grad_assistant.config import get_settings
from grad_assistant.core.models import Document
from grad_assistant.crawl.cleaning import MarkdownCleaner
from grad_assistant.ingest.chunker import SemanticChunker
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore


async def fetch(urls: list[str]) -> list[Document]:
    cleaner = MarkdownCleaner()
    docs = []
    async with AsyncWebCrawler(config=BrowserConfig(headless=True)) as crawler:
        for url in urls:
            result = await crawler.arun(url=url, config=CrawlerRunConfig())
            if not result.success or not result.markdown:
                print(f"FAILED to fetch {url}")
                continue
            content = cleaner.clean(str(result.markdown))
            title = (result.metadata or {}).get("title", "") or url
            docs.append(Document(url=url, title=title, content=content))
            print(f"fetched {url} ({len(content)} chars)")
    return docs


async def main() -> None:
    urls = sys.argv[1:]
    if not urls:
        print(__doc__)
        sys.exit(1)

    settings = get_settings()
    docs = await fetch(urls)
    if not docs:
        print("Nothing fetched, nothing ingested.")
        sys.exit(1)

    chunker = SemanticChunker(
        chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap
    )
    chunks = chunker.chunk_documents(docs)
    print(f"{len(chunks)} chunks from {len(docs)} pages")

    embedder = FastEmbedEmbedder(settings)
    store = QdrantStore(settings, dimension=embedder.dimension)
    await store.ensure_collection()

    dense = embedder.embed([c.enriched_content for c in chunks])
    sparse = None
    if hasattr(embedder, "embed_sparse"):
        sparse = embedder.embed_sparse([c.enriched_content for c in chunks])
    await store.upsert(chunks, dense, sparse)
    print(f"upserted {len(chunks)} chunks")


if __name__ == "__main__":
    asyncio.run(main())
