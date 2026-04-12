#!/usr/bin/env python3
"""Ingest crawled documents: chunk → contextualize → embed → store in Qdrant."""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.config import get_settings
from grad_assistant.core.models import Document
from grad_assistant.crawl.cleaning import MarkdownCleaner
from grad_assistant.ingest.chunker import SemanticChunker
from grad_assistant.ingest.contextualizer import ChunkContextualizer
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore
from grad_assistant.llm import LiteLLMProvider


async def main():
    settings = get_settings()
    raw_dir = settings.crawl_output_dir

    # Load raw documents
    doc_files = list(raw_dir.glob("*.json"))
    if not doc_files:
        print(f"No documents found in {raw_dir}. Run crawl_university.py first.")
        return

    documents: list[Document] = []
    for f in doc_files:
        data = json.loads(f.read_text())
        documents.append(Document(**data))
    print(f"Loaded {len(documents)} raw documents")

    # Clean
    cleaner = MarkdownCleaner()
    for doc in documents:
        doc.content = cleaner.clean(doc.content)
    documents = [d for d in documents if d.content]
    print(f"After cleaning: {len(documents)} documents")

    # Chunk
    chunker = SemanticChunker(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
    chunks = chunker.chunk_documents(documents)
    print(f"Created {len(chunks)} chunks")

    # Contextualize (optional — skip with --no-context flag)
    if "--no-context" not in sys.argv:
        print("Contextualizing chunks (this may take a while with local LLM)...")
        llm = LiteLLMProvider(settings)
        contextualizer = ChunkContextualizer(llm)
        chunks = await contextualizer.contextualize(chunks)
    else:
        print("Skipping contextualization (--no-context flag)")

    # Embed
    print("Embedding chunks...")
    embedder = FastEmbedEmbedder(settings)
    texts = [c.enriched_content for c in chunks]
    dense_vectors = embedder.embed(texts)
    sparse_vectors = embedder.embed_sparse(texts)
    print(f"Embedded {len(dense_vectors)} chunks (dense={embedder.dimension}d)")

    # Store
    print("Storing in Qdrant...")
    store = QdrantStore(settings, dimension=embedder.dimension)
    await store.ensure_collection()
    await store.upsert(chunks, dense_vectors, sparse_vectors)
    await store.close()

    print(f"Done. {len(chunks)} chunks stored in collection '{settings.qdrant_collection}'")


if __name__ == "__main__":
    asyncio.run(main())
