---
title: Original Tech Stack Plan (historical)
---

!!! warning "This is the original April 2026 plan. The implementation has since diverged."
    Several decisions in this document were revised during build. See [Plan vs Reality](deviations.md) for the full diff and the reasoning behind each switch. The current architecture is documented under [Architecture](../architecture/overview.md).

# Graduate Admissions AI Assistant — Tech Stack Plan

## Context

Building a chatbot for University of Southern Mississippi that handles prospective graduate student inquiries. Replaces thousands of repetitive coordinator emails. Must be exceptional quality — not a toy.

**User decisions:**
- LLM: Pluggable (Ollama local / API — swappable, not a hard constraint)
- Embeddings: Self-hosted (fastembed / Nomic Embed V2)
- Deployment: Docker
- Frontend: API-only (FastAPI)
- Target: University of Southern Mississippi (usm.edu)

---

## Final Tech Stack

| Layer | Choice | Rationale |
|---|---|---|
| **Orchestration** | LangGraph | Stateful agent graphs with cycles, CRAG pattern |
| **LLM** | Ollama (default) + LiteLLM proxy | LiteLLM gives unified interface — swap Ollama/Claude/OpenAI via env var |
| **Embeddings** | fastembed (Nomic Embed Text V1.5) | Runs on CPU, no API dependency, 768-dim, good quality |
| **Vector DB** | Qdrant | Native hybrid search (dense + sparse), Docker-friendly, lightweight |
| **BM25/Sparse** | Qdrant sparse vectors (SPLADE) | Built into Qdrant — no separate BM25 index needed |
| **Reranker** | cross-encoder (ms-marco-MiniLM) via sentence-transformers | Lighter than ColBERT, runs fine on CPU, good enough reranking |
| **Crawling** | Crawl4AI | JS rendering, clean markdown output, adaptive selectors |
| **PDF parsing** | PyMuPDF | Fast, reliable, handles university handbooks |
| **API** | FastAPI | Async, typed, WebSocket support for streaming |
| **Evaluation** | RAGAS | Standard RAG metrics, synthetic test generation |
| **Logging** | structlog | Structured JSON logging |
| **Config** | pydantic-settings | Typed config from env vars / .env file |

### Why LiteLLM as the LLM layer
Instead of coupling to Ollama directly, we use LiteLLM as a thin proxy. One interface, swap models via config:
- `ollama/llama3.1:8b` for local dev
- `anthropic/claude-sonnet-4-20250514` if you want quality
- `openai/gpt-4o` if needed
No code changes. Just change `MODEL_NAME` in `.env`.

### Why Qdrant over alternatives
- **vs ChromaDB**: Qdrant has native sparse vector support (hybrid search built-in), better performance at scale
- **vs PgVector**: Qdrant is purpose-built for vector search, doesn't need Postgres overhead, sparse vectors are first-class

### Why cross-encoder over ColBERT
- ColBERT (RAGatouille) needs index-time token embeddings, heavier on CPU
- cross-encoder reranker runs at query time only, on a small candidate set (top-20 → top-5)
- ms-marco-MiniLM is 66MB, runs fast on CPU, strong reranking quality

---

## Docker Compose Services

```yaml
services:
  qdrant:        # Vector DB — port 6333
  ollama:        # LLM serving — port 11434 (optional, can use external API)
  app:           # FastAPI application — port 8000
```

Ollama service is optional — if user sets `LLM_PROVIDER=anthropic`, it just calls the API.

---

## Crawl Strategy for usm.edu

Target pages:
1. **Graduate school main**: admissions, requirements, deadlines, financial aid
2. **Department program pages**: each graduate program's requirements, curriculum
3. **PDF handbooks**: graduate catalog, program-specific handbooks
4. **FAQ pages**: commonly asked questions

Approach:
- Seed URLs → Crawl4AI with depth limits and domain filtering
- Extract PDFs separately with PyMuPDF
- Output: clean markdown files organized by source
- Store raw + cleaned versions for reprocessing

---

## Ingestion Pipeline

```
crawled markdown/PDF text
        │
        ▼
  semantic chunking (by headers/sections, ~500 token chunks with overlap)
        │
        ▼
  contextual enrichment (LLM adds chunk-level context preamble)
        │
        ▼
  embed (fastembed Nomic) + sparse vectors (SPLADE via fastembed)
        │
        ▼
  upsert to Qdrant (dense + sparse in same collection)
```

**Contextual enrichment note**: This uses the LLM to prepend context to each chunk before embedding. On local Ollama it'll be slow for initial ingestion but it's a one-time batch job. If too slow, skip it and rely on good chunking + metadata.

---

## Implementation Phases

### Phase 1: Project scaffold + config
- `pyproject.toml` with all dependencies
- `src/grad_assistant/config.py` — pydantic-settings config
- `docker-compose.yml` — Qdrant + Ollama + app
- `.env.example`
- Basic project structure (all `__init__.py` files)

### Phase 2: Crawl + ingest pipeline
- `src/grad_assistant/crawl/crawler.py` — Crawl4AI wrapper for usm.edu
- `src/grad_assistant/crawl/pdf_extractor.py` — PyMuPDF extraction
- `src/grad_assistant/crawl/cleaning.py` — markdown cleaning, section detection
- `src/grad_assistant/ingest/chunker.py` — semantic chunking
- `src/grad_assistant/ingest/contextualizer.py` — LLM context enrichment
- `src/grad_assistant/ingest/embedder.py` — fastembed batch embedding
- `src/grad_assistant/ingest/store.py` — Qdrant upsert (dense + sparse)
- `scripts/crawl_university.py` — CLI entry point
- `scripts/ingest_documents.py` — CLI entry point

### Phase 3: Retrieval
- `src/grad_assistant/retrieval/hybrid.py` — Qdrant hybrid search (dense + sparse, RRF fusion)
- `src/grad_assistant/retrieval/reranker.py` — cross-encoder reranking
- `src/grad_assistant/retrieval/cache.py` — CAG for stable FAQ content

### Phase 4: Agent
- `src/grad_assistant/agent/graph.py` — LangGraph state machine (classify → retrieve → evaluate → generate → validate)
- `src/grad_assistant/agent/nodes.py` — each node function
- `src/grad_assistant/agent/tools.py` — retrieval tools the agent can call
- `src/grad_assistant/agent/prompts.py` — system prompts with university context

### Phase 5: API
- `src/grad_assistant/api/app.py` — FastAPI app factory
- `src/grad_assistant/api/routes.py` — `/chat`, `/health`, `/admin/reindex`
- `src/grad_assistant/api/middleware.py` — rate limiting, CORS, request logging

### Phase 6: Evaluation
- `src/grad_assistant/evaluation/ragas_eval.py`
- `src/grad_assistant/evaluation/test_sets.py`
- `scripts/run_evaluation.py`

---

## Key Dependencies

```
langgraph>=0.4
langchain-core>=0.3
litellm>=1.40
crawl4ai>=0.4
fastembed>=0.4
qdrant-client>=1.12
sentence-transformers>=3.0
fastapi>=0.115
uvicorn>=0.30
pydantic-settings>=2.0
pymupdf>=1.25
httpx>=0.28
structlog>=24.0
ragas>=0.2
```

---

## Verification

1. `docker compose up` — all services start
2. `python scripts/crawl_university.py` — crawls usm.edu pages
3. `python scripts/ingest_documents.py` — chunks, embeds, stores in Qdrant
4. `curl localhost:8000/chat -d '{"message": "What are the GRE requirements for CS PhD?"}'` — returns grounded answer
5. `python scripts/run_evaluation.py` — RAGAS metrics on test set
