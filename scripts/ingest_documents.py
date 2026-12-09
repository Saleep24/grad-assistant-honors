#!/usr/bin/env python3
"""Ingest documents: chunk → (optional contextualize) → embed → store in Qdrant.

Sources supported:
    --pdf <path>    Load a single PDF (uses PDFExtractor)
    (default)       Load all JSON documents from CRAWL_OUTPUT_DIR (crawler output)

Flags:
    --no-context    Skip LLM contextualization (faster, works without LLM)
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

# Block any GPU probing — prevents AMD/NVIDIA driver conflicts with torch/onnx.
# Must run before importing any ML library.
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
os.environ.setdefault("ROCR_VISIBLE_DEVICES", "-1")
os.environ.setdefault("HIP_VISIBLE_DEVICES", "-1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.config import get_settings
from grad_assistant.core.models import Document
from grad_assistant.crawl.cleaning import MarkdownCleaner
from grad_assistant.crawl.pdf_extractor import PDFExtractor
from grad_assistant.ingest.chunker import SemanticChunker
from grad_assistant.ingest.contextualizer import ChunkContextualizer
from grad_assistant.ingest.embedder import FastEmbedEmbedder
from grad_assistant.ingest.store import QdrantStore
from grad_assistant.llm import LiteLLMProvider
from grad_assistant.providers.meta_llama import MetaLlamaProvider


async def load_documents(args, settings) -> list[Document]:
    if args.pdf:
        path = Path(args.pdf)
        if not path.exists():
            print(f"PDF not found: {path}")
            sys.exit(1)
        print(f"Loading PDF: {path}")
        extractor = PDFExtractor()
        documents = await extractor.load([path])
        print(f"Extracted {len(documents)} document(s) from PDF")
        return documents

    raw_dir = settings.crawl_output_dir
    doc_files = list(raw_dir.glob("*.json"))
    if not doc_files:
        print(f"No documents found in {raw_dir}. Run crawl_university.py or use --pdf.")
        sys.exit(1)
    documents = [Document(**json.loads(f.read_text())) for f in doc_files]
    print(f"Loaded {len(documents)} raw documents from {raw_dir}")
    return documents


def build_llm(settings):
    if settings.llm_model.startswith("meta/"):
        return MetaLlamaProvider(settings)
    return LiteLLMProvider(settings)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest documents into Qdrant.")
    parser.add_argument("--pdf", type=str, help="Path to a PDF file to ingest")
    parser.add_argument("--no-context", action="store_true", help="Skip contextual enrichment")
    args = parser.parse_args()

    settings = get_settings()
    documents = await load_documents(args, settings)

    # Clean crawler output only — PDFs don't need markdown cleaning
    if not args.pdf:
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

    # Contextualize (optional)
    if not args.no_context:
        print("Contextualizing chunks via LLM (use --no-context to skip)...")
        llm = build_llm(settings)
        contextualizer = ChunkContextualizer(llm)
        chunks = await contextualizer.contextualize(chunks)
    else:
        print("Skipping contextualization")

    # Embed + store in batches to keep memory flat and show progress
    print("Embedding + storing in batches (dense + sparse)...", flush=True)
    embedder = FastEmbedEmbedder(settings)
    store = QdrantStore(settings, dimension=embedder.dimension)
    await store.ensure_collection()

    batch_size = 32
    total = len(chunks)
    for i in range(0, total, batch_size):
        batch = chunks[i : i + batch_size]
        texts = [c.enriched_content for c in batch]
        # Small dense batches keep peak memory under 5 GB (32 at once peaked at 13 GB,
        # more than a free Colab runtime has) and run faster on CPU.
        dense = embedder.embed(texts, batch_size=8)
        sparse = embedder.embed_sparse(texts, batch_size=len(texts))
        await store.upsert(batch, dense, sparse)
        print(f"  [{i + len(batch)}/{total}] upserted", flush=True)

    await store.close()
    print(f"\nDone. {total} chunks stored in '{settings.qdrant_collection}'.")


if __name__ == "__main__":
    asyncio.run(main())
