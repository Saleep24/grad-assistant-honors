# Architecture Overview

Three channels feed into one agent. The agent runs on a fixed graph that can take a fast path through cache, or a full Corrective-RAG cycle that grades its own retrieval and validates its own output.

```mermaid
flowchart TB
    subgraph Channels
        WebUI[Web UI<br/>FastAPI + static HTML]
        CLI[CLI<br/>scripts/chat.py]
        Email[Email loop<br/>scripts/email_autoreply.py]
    end

    subgraph Agent["LangGraph CRAG Agent (8 nodes)"]
        direction LR
        classify --> cache_lookup
        classify --> retrieve
        cache_lookup -->|hit + judge YES| OUT((response))
        cache_lookup -->|miss / judge NO| retrieve
        retrieve --> evaluate
        evaluate -->|sufficient| generate
        evaluate -->|insufficient| retrieve
        generate --> validate
        validate -->|faithful| cache_write
        validate -->|unfaithful| fallback
        cache_write --> OUT
        fallback --> OUT
    end

    subgraph Retrieval
        Hybrid[HybridRetriever<br/>dense + sparse + rerank]
        CAG[CAGRetriever<br/>full document]
    end

    subgraph Storage
        QCorpus[(Qdrant: grad_assistant<br/>RAG corpus)]
        QCache[(Qdrant: grad_cache<br/>Q→A cache)]
    end

    subgraph LLM
        Lite[LiteLLM → Gemini / Claude / GPT / Ollama]
        Meta[Meta Llama<br/>direct httpx client]
    end

    Channels --> Agent
    Agent --> LLM
    Agent --> Retrieval
    Agent --> QCache
    Hybrid --> QCorpus
```

## The 8 nodes

| Node | Role | LLM call? |
|---|---|---|
| `classify` | SIMPLE / MODERATE / COMPLEX — gates whether to consult cache | yes |
| `cache_lookup` | Vector lookup → strict cosine gate → LLM judge | yes (judge only on hit) |
| `retrieve` | Run the configured `Retriever` (Hybrid or CAG); rewrite `file://` URLs | no |
| `evaluate` | Is the retrieved context sufficient? (CRAG corrective gate) | yes |
| `generate` | Compose the answer with a channel-aware system prompt | yes |
| `validate` | Faithfulness check — every claim in the answer must be in context | yes |
| `cache_write` | Persist the answer if faithful + high-confidence + cacheable | no |
| `fallback` | Strict-grounding regeneration when validation fails | yes |

Best case: 1 LLM call (cache hit + judge YES).<br/>
Typical: 4 calls (classify + evaluate + generate + validate).<br/>
Worst: 5 calls (everything plus fallback).

## Tech stack — what's actually running

| Layer | Choice | Notes |
|---|---|---|
| Orchestration | **LangGraph** | Stateful graph with cycles |
| LLM (default) | **Gemini 3.8 Flash** via **LiteLLM** | Structured output for validate and cache judge; retry with backoff |
| LLM (alternates) | Claude / GPT / Ollama via LiteLLM, or Meta Llama via a direct httpx client | Swap with `LLM_MODEL` env var |
| Dense embeddings | **Nomic Embed Text v1.5** (768-dim) | CPU via fastembed/ONNX |
| Sparse embeddings | **Qdrant BM42** | Attention-based sparse, hybrid via RRF |
| Reranker | **ms-marco-MiniLM-L-6-v2** | Cross-encoder, top-20 → top-5 |
| Vector DB | **Qdrant** | Two collections: `grad_assistant` (corpus), `grad_cache` (Q→A cache) |
| Web crawl | **Crawl4AI** (Playwright) | JS rendering, clean markdown |
| PDF parsing | **PyMuPDF** | Fast text extraction |
| API | **FastAPI + uvicorn** | Async, typed, lifespan startup hook |
| Email | stdlib `imaplib` + `smtplib` | Auto-detects `[Gmail]/Drafts` |
| Config | **pydantic-settings** | All from `.env` |
| Logging | **structlog** | Structured JSON |
| Package manager | **uv** | Lockfile-based |
| Docs site | **MkDocs Material** | This site |

If a section of the [original plan](../research/original-plan.md) doesn't appear here, it was changed — read [Plan vs Reality](../research/deviations.md) for the reasoning.

## Where the SOLID seams are

Five protocols carry the system. Concrete classes implement them; nothing in the graph or the agent depends on a concrete class:

```python
LLMProvider     # llm.LiteLLMProvider, providers.MetaLlamaProvider
Embedder        # ingest.embedder.FastEmbedEmbedder
VectorStore     # ingest.store.QdrantStore
Reranker        # retrieval.reranker.CrossEncoderReranker
Retriever       # retrieval.hybrid.HybridRetriever, retrieval.cag.CAGRetriever
SemanticCache   # retrieval.semantic_cache.QdrantSemanticCache
CacheJudge      # retrieval.cache_judge.LLMCacheJudge
DocumentLoader  # crawl.* implementations
```

`api/dependencies.py` is the single place these get wired together. Adding a new LLM provider, a new retrieval strategy, or swapping the cache backend (Qdrant → Redis, say) means: write one class, register it in `dependencies.py`, update the env var. No other file changes.

See [Developer Standards](../developer/standards.md) for the conventions that keep this property.
