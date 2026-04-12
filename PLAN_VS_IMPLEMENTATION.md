# Plan vs Implementation — Decision Log

This document tracks where the implementation followed the original README/plan and where it deviated, with rationale. Use this as a reference when revisiting architectural decisions.

## What We Followed

| README/Plan | Implementation | File(s) |
|---|---|---|
| Agentic RAG with CRAG pattern | LangGraph graph: classify → retrieve → evaluate → generate → validate → fallback | `agent/graph.py`, `agent/nodes.py` |
| Hybrid retrieval (dense + sparse) | Qdrant dense + SPLADE sparse with RRF fusion | `retrieval/hybrid.py`, `ingest/store.py` |
| Contextual retrieval enrichment | LLM generates preamble per chunk before embedding | `ingest/contextualizer.py` |
| Cache-Augmented Generation (CAG) | In-memory vector cache with cosine similarity threshold | `retrieval/cache.py` |
| Crawl4AI for web crawling | BFS crawler with depth limits, domain filtering, JS rendering | `crawl/crawler.py` |
| PyMuPDF for PDF extraction | Page-by-page text extraction from PDF handbooks | `crawl/pdf_extractor.py` |
| Self-correcting retrieval | Graph retries retrieval with reformulation when eval returns INSUFFICIENT | `agent/graph.py` routing logic |
| Faithfulness validation | Validate node checks answer against context, fallback node regenerates with strict grounding | `agent/nodes.py` |
| Adaptive routing (simple/moderate/complex) | Classify node routes SIMPLE → cache lookup, MODERATE/COMPLEX → full retrieval | `agent/nodes.py`, `agent/graph.py` |
| Semantic chunking with overlap | Section-aware chunking by markdown headers, paragraph splitting, configurable overlap | `ingest/chunker.py` |
| FastAPI API-only | App factory with /chat, /health, /admin endpoints | `api/app.py`, `api/routes.py` |
| Docker deployment | Qdrant + Ollama (optional) + App in docker-compose | `docker-compose.yml`, `Dockerfile` |
| pydantic-settings config | Single Settings class, all config from .env | `config.py` |
| structlog logging | Structured JSON logging with request middleware | `api/middleware.py`, `api/app.py` |
| RAGAS evaluation | Evaluation script with faithfulness, relevancy, precision, recall | `scripts/run_evaluation.py` |

## Where We Deviated

### 1. ColBERT → Cross-Encoder Reranker

**Plan said:** ColBERT reranking via RAGatouille for token-level late interaction matching.

**We built:** Cross-encoder reranker using `ms-marco-MiniLM-L-6-v2` via sentence-transformers.

**Why:** ColBERT (RAGatouille) requires generating per-token embeddings at index time, making it heavier on CPU and adding complexity to the ingestion pipeline. A cross-encoder operates only at query time on a small candidate set (top-20 → top-5), is 66MB, and runs fast on CPU. For an MVP, the quality difference is marginal while the complexity difference is significant.

**Revisit when:** Moving to GPU infrastructure or handling >100k chunks where ColBERT's pre-computed token embeddings would amortize the index-time cost.

---

### 2. Separate BM25 Index → Qdrant Sparse Vectors

**Plan said:** Separate BM25 index using rank-bm25 or tantivy/Elasticsearch alongside Qdrant for dense vectors. Three distinct retrieval backends.

**We built:** Single Qdrant collection with both dense vectors (Nomic Embed) and sparse vectors (SPLADE via fastembed's `bm42-all-minilm-l6-v2-attentions`). Qdrant handles RRF fusion natively.

**Why:** Running a separate BM25 service adds operational complexity (another container, another data sync concern). Qdrant's native sparse vector support with built-in RRF fusion gives us equivalent hybrid search in a single store. Fewer moving parts, same retrieval quality.

**Revisit when:** If Qdrant's sparse search proves insufficient for very specific keyword queries, or if we need full-text search features (stemming, phrase matching) that SPLADE doesn't cover.

---

### 3. agent/tools.py — Not Created

**Plan said:** Agent tools module for search, calendar lookup, etc.

**We built:** Agent uses LangGraph node functions directly. No tool-calling pattern.

**Why:** The CRAG agent doesn't need dynamic tool selection — its flow is a fixed state machine (classify → retrieve → evaluate → generate → validate). Tool-calling adds indirection without benefit here. The agent always retrieves via the same hybrid pipeline.

**Revisit when:** Adding capabilities like calendar lookup, live web search, or multi-source routing where the agent needs to dynamically choose which tool to use at runtime.

---

### 4. evaluation/ Module — Simplified

**Plan said:** Separate `evaluation/ragas_eval.py`, `evaluation/test_sets.py`, `evaluation/guardrails.py` modules.

**We built:** Inline evaluation in `scripts/run_evaluation.py`. Empty `evaluation/` module as placeholder.

**Why:** For MVP, the evaluation pipeline is a single script that loads a test set, runs the agent, and optionally computes RAGAS metrics. Splitting into three modules is premature — the interfaces aren't clear yet until we have real eval data.

**Revisit when:** Building CI/CD evaluation gates, adding custom metrics beyond RAGAS, or needing programmatic guardrail checks in the serving path.

---

## What We Added (Not in Original Plan)

### 1. core/ Module — Protocols, Models, Exceptions

**Why added:** The README had no abstraction layer. Every module would have been coupled to concrete implementations. Adding `core/protocols.py` with `LLMProvider`, `Embedder`, `VectorStore`, `Reranker`, `DocumentLoader` protocols means any component can be swapped without touching the rest of the system. This is the backbone of the SOLID architecture.

**Files:** `core/protocols.py`, `core/models.py`, `core/exceptions.py`

---

### 2. api/dependencies.py — Dependency Injection Wiring

**Why added:** The README didn't address how components get constructed and composed. Without DI, every endpoint would construct its own embedder/store/retriever — duplicating state and creating initialization overhead. `dependencies.py` is the single place where the object graph is assembled.

**Files:** `api/dependencies.py`

---

### 3. llm.py — LiteLLM Provider

**Why added:** The README assumed direct Ollama usage. We wrapped it in LiteLLM so you can swap between `ollama/llama3.1:8b`, `anthropic/claude-sonnet-4-20250514`, or `openai/gpt-4o` by changing one env var. Zero code changes to switch providers.

**Files:** `llm.py`

---

## Open Items for Future Iterations

These were in the README but intentionally deferred:

| Item | README Section | Why Deferred |
|---|---|---|
| WebSocket streaming | Architecture diagram | MVP uses sync POST; streaming is a UI concern |
| Email auto-reply gateway | Build Order phase 6 | Separate integration project |
| Monitoring (LangSmith) | Tech Stack table | Needs real traffic to be useful |
| tests/ directory | Project Structure | Need stable interfaces before writing tests |
| guardrails.py | evaluation/ | Validation is in the agent graph; separate guardrail module is premature |
| Few-shot examples in prompts | agent/prompts.py | Need real student questions first |
| Multi-step agentic retrieval for COMPLEX queries | Agent Flow diagram | Currently MODERATE and COMPLEX take the same path; differentiation needs real usage data |
