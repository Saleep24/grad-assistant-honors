# Codebase Tour

A file-by-file map. Most modules are < 100 lines and do one thing.

## Top level

```
grad-assistant/
├── pyproject.toml             # uv-managed Python deps
├── .python-version            # 3.12 — newer breaks lxml
├── .env.example               # canonical config template
├── docker-compose.yml         # Qdrant + app + email worker (alternate deploy)
├── Dockerfile                 # multi-stage build for the app image
├── mkdocs.yml                 # this docs site
├── README.md                  # high-level pitch + pointer to docs
├── docs/                      # this site, source markdown
├── deploy/                    # systemd-native deployment
├── .github/workflows/         # CI / CD
├── src/grad_assistant/        # the code
└── scripts/                   # CLI entry points
```

## `src/grad_assistant/`

### `core/` — the seams

| File | What |
|---|---|
| `protocols.py` | All `Protocol` interfaces — `LLMProvider`, `Embedder`, `VectorStore`, `Reranker`, `Retriever`, `SemanticCache`, `CacheJudge`, `DocumentLoader` |
| `models.py` | I/O models — `Document`, `Chunk`, `RetrievalResult`, `ChatRequest`, `ChatResponse`, `CacheEntry`, `CacheHit`, `UsageStats` |
| `exceptions.py` | Domain exceptions (`LLMError`, etc.) |

If you change a `Protocol` here, look at every file that imports it.

### `config.py` + `llm.py`

- `config.py` — `Settings` class. All env vars. Single source of truth.
- `llm.py` — `LiteLLMProvider`, the default LLM adapter for Anthropic / OpenAI / Ollama.

### `providers/`

| File | What |
|---|---|
| `meta_llama.py` | `MetaLlamaProvider` — direct httpx client for `api.llama.com`. Has retry-with-backoff for 429s. Tracks `UsageStats`. |

LiteLLM doesn't support Meta's response format, so this provider exists. Routed via the `meta/` model prefix in `dependencies.py`.

### `crawl/`

| File | What |
|---|---|
| `crawler.py` | Crawl4AI BFS crawler with depth + domain filters |
| `pdf_extractor.py` | PyMuPDF page-by-page extractor |
| `cleaning.py` | Markdown cleanup, section detection |

### `ingest/`

| File | What |
|---|---|
| `chunker.py` | Section-aware semantic chunking with overlap |
| `contextualizer.py` | (Optional) per-chunk LLM context preamble |
| `embedder.py` | `FastEmbedEmbedder` — Nomic dense + BM42 sparse |
| `store.py` | `QdrantStore` — corpus collection, hybrid `query_points` with RRF |

### `retrieval/`

| File | What |
|---|---|
| `hybrid.py` | `HybridRetriever` — embed + Qdrant hybrid + rerank |
| `reranker.py` | `CrossEncoderReranker` — top-20 → top-5 |
| `cag.py` | `CAGRetriever` — load full document, return whole |
| `semantic_cache.py` | `QdrantSemanticCache` — Q→A cache, separate collection |
| `cache_judge.py` | `LLMCacheJudge` — YES/NO post-hit validator |
| `cache_policy.py` | Heuristics — `classify_ttl`, `extract_program`, `is_cacheable` |

### `agent/`

| File | What |
|---|---|
| `graph.py` | `build_graph()` — LangGraph `StateGraph`, all routing edges |
| `nodes.py` | 8 node factories + `AgentState` `TypedDict` |
| `prompts.py` | `SYSTEM_PROMPT`, `EMAIL_SYSTEM_PROMPT`, `CLASSIFY_PROMPT`, `EVALUATE_PROMPT`, `GENERATE_PROMPT`, `VALIDATE_PROMPT`, `CACHE_JUDGE_PROMPT` |

The graph is the thinnest layer — read `graph.py` end-to-end and you understand the entire control flow.

### `email/`

| File | What |
|---|---|
| `inbox.py` | IMAP unseen-email reader |
| `drafter.py` | Save reply to `[Gmail]/Drafts` (auto-detects via `\Drafts` flag) |
| `sender.py` | SMTP send when confidence ≥ threshold |

### `api/`

| File | What |
|---|---|
| `app.py` | `create_app()` factory + lifespan startup hook (creates cache collection) |
| `routes.py` | `/api/chat`, `/api/health`, `/api/admin/ensure-collection`, `/api/admin/ensure-cache` |
| `middleware.py` | Logging, CORS |
| `dependencies.py` | DI container — `get_llm`, `get_embedder`, `get_store`, `get_retriever`, `get_semantic_cache`, `get_cache_judge`, `get_agent` |
| `static/index.html` | USM-themed chat UI |

`dependencies.py` is the most important file in this section. Read it to understand object construction order.

## `scripts/`

| File | What |
|---|---|
| `chat.py` | Interactive CLI (Rich) for testing |
| `crawl_university.py` | Crawl an entire university site |
| `extract_cs_catalog.py` | Targeted CS-only catalog extractor |
| `ingest_documents.py` | Chunk + embed + store (PDF or JSON) |
| `email_autoreply.py` | Email poll loop |
| `run_evaluation.py` | RAGAS metrics |

## `deploy/`

| File | What |
|---|---|
| `install.sh` | One-shot installer — Qdrant binary, systemd units, linger |
| `auto-update.sh` | Pull-and-restart (used by the GitHub Actions runner) |
| `systemd/grad-qdrant.service` | Qdrant under systemd user |
| `systemd/grad-api.service` | uvicorn under systemd user |
| `systemd/grad-email.service` | Email poll loop under systemd user |
| `systemd/grad-runner.service` | GitHub Actions self-hosted runner |

See [Operations → Deployment](../operations/deployment.md).

## Adding a component

### A new LLM provider

1. Implement `LLMProvider` (`async def generate(prompt, system="") -> str`) in `providers/<name>.py`.
2. Add a routing branch in `api/dependencies.py::get_llm()`.
3. Add the model prefix to `.env.example` and `LLM_MODEL` docs.

The `MetaLlamaProvider` is the template — copy it.

### A new retriever

1. Implement `Retriever` (`async def retrieve(query) -> list[RetrievalResult]`) in `retrieval/<name>.py`.
2. Add a routing branch in `api/dependencies.py::get_retriever()`.
3. Add the mode value to `.env.example` and `RETRIEVAL_MODE` docs.

### A new cache backend

1. Implement `SemanticCache` (`ensure_ready`, `lookup`, `store`, `evict_by_chunk_ids`) in `retrieval/<name>.py`.
2. Replace `QdrantSemanticCache` in `api/dependencies.py::get_semantic_cache()`.

The agent never sees the change.

## Smoke tests without tests

There is no `tests/` directory yet. For a quick verification that everything still wires together, the cache work uses this pattern (also useful when refactoring the graph):

```python
from grad_assistant.agent.graph import build_graph
from grad_assistant.api.dependencies import _NoOpSemanticCache
from grad_assistant.config import get_settings

class _StubLLM:
    async def generate(self, p, system=""): return "SIMPLE"
    async def generate_structured(self, p, system="", response_format=None): return ""

class _StubRetriever:
    async def retrieve(self, q): return []

class _StubJudge:
    async def is_match(self, *a, **k): return False

g = build_graph(
    llm=_StubLLM(),
    retriever=_StubRetriever(),
    cache=_NoOpSemanticCache(),
    judge=_StubJudge(),
    settings=get_settings(),
)
print(sorted(g.nodes.keys()))
# → ['__start__', 'cache_lookup', 'cache_write', 'classify',
#    'evaluate', 'fallback', 'generate', 'retrieve', 'validate']
```

That's how you verify the protocol seam is intact without running real models.
