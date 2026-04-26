# Plan vs Reality

The original [tech stack plan](original-plan.md) and the [project proposal](original-proposal.md) are preserved unedited for context. They do not match the shipped system. This page is the diff and, more importantly, the *why* behind every switch.

Read this first if you're trying to reconcile something the plan promises against what's actually in the code.

---

## What we kept

| Plan said | We shipped | Notes |
|---|---|---|
| LangGraph CRAG agent | ✅ 8-node graph (was 7, added `cache_write`) | `agent/graph.py` |
| Qdrant for vectors | ✅ Two collections — `grad_assistant` (corpus), `grad_cache` (Q→A cache) | `ingest/store.py`, `retrieval/semantic_cache.py` |
| Hybrid dense + sparse search | ✅ Nomic Embed + BM42, RRF fusion | `ingest/embedder.py` |
| FastEmbed local embeddings | ✅ Nomic v1.5 + BM42 | `ingest/embedder.py` |
| Crawl4AI for web crawl | ✅ | `crawl/crawler.py` |
| PyMuPDF for PDFs | ✅ | `crawl/pdf_extractor.py` |
| Self-correcting retrieval | ✅ Evaluate node retries with reformulation | `agent/nodes.py` |
| Faithfulness validation | ✅ Validate + fallback | `agent/nodes.py` |
| FastAPI API layer | ✅ Plus a USM-themed Web UI | `api/app.py`, `api/static/index.html` |
| pydantic-settings | ✅ | `config.py` |
| structlog | ✅ | everywhere |

---

## What we switched, and why

### 1. ColBERT reranker → cross-encoder (`ms-marco-MiniLM-L-6-v2`)

**Plan:** ColBERT via RAGatouille for token-level late interaction.

**Reality:** Cross-encoder reranker via `sentence-transformers`.

**Why:** ColBERT generates per-token embeddings at index time, which makes the ingest pipeline heavier and slower. A cross-encoder runs only at query time on a 20-document candidate set. ms-marco-MiniLM is 66 MB, runs at <200 ms on CPU, and the answer-quality difference for a graduate-handbook domain is marginal.

**Revisit when:** moving to GPU infra, or scaling past ~100K chunks where ColBERT's pre-computed token embeddings would amortize.

---

### 2. Separate BM25 service → Qdrant sparse vectors (BM42)

**Plan:** A separate BM25 index (rank-bm25 / Tantivy / Elasticsearch) alongside Qdrant for dense vectors.

**Reality:** Single Qdrant collection storing both dense and sparse vectors. Hybrid via Qdrant's native `FusionQuery(Fusion.RRF)`.

**Why:** A second index is a second container, a second sync pipeline, and a second failure mode. Qdrant's BM42 (`Qdrant/bm42-all-minilm-l6-v2-attentions`) gave us comparable quality with one store and one ingest path. The fusion happens server-side — no client-side blending code.

**Revisit when:** BM42 stops being good enough for a specific query class (full-text search with stemming, phrase matching, fielded queries).

---

### 3. Default LLM: Ollama → Meta Llama 4 Maverick (with LiteLLM kept as fallback)

**Plan:** Ollama + LiteLLM proxy.

**Reality:** Meta Llama 4 Maverick 17B as the default, via a direct httpx client (`providers/meta_llama.py`). LiteLLM still wraps Anthropic / OpenAI / Ollama for swapping.

**Why:**

- Maverick's 128K context window is what makes CAG mode (full bulletin in context) viable.
- Quality on grounded summarisation is significantly better than Llama 3.1 8B local.
- It's also free during the Llama API preview.

**Why direct httpx and not LiteLLM:** Meta's API response format is non-standard and didn't round-trip through LiteLLM cleanly when we built this. Routing in `dependencies.py` checks the `meta/` prefix and dispatches to `MetaLlamaProvider`; everything else still goes through `LiteLLMProvider`.

---

### 4. CAG retrieval mode added (parallel to RAG)

**Plan:** RAG via Qdrant only.

**Reality:** Two retrievers behind one `Retriever` protocol — `HybridRetriever` (RAG) and `CAGRetriever` (loads one document, returns it whole).

**Why:** For bounded sources that fit in the LLM context window (e.g., the CS catalog at ~12K tokens, or even the full bulletin at ~120K), CAG is dramatically simpler — no embeddings, no Qdrant, no rerank, no chunk drift. The Maverick context budget made this practical. For larger corpora RAG is still required.

**Switch via:** `RETRIEVAL_MODE=rag` or `RETRIEVAL_MODE=cag` in `.env`. Zero code changes.

---

### 5. Cache: JSON file Q&A pairs → Qdrant semantic Q→A cache with LLM judge

**Plan (early):** "ResponseCache" as an in-memory cache of pre-computed Q&A pairs loaded from a JSON file, hit via cosine similarity ≥ 0.85.

**Reality:** A Qdrant-backed semantic Q→A cache that *learns* from successfully-answered questions, gated by a strict cosine-distance threshold (0.10) **and** an LLM judge that confirms the cached answer actually addresses the new question.

**Why:**

- The JSON cache was static and small — useful only for explicitly-curated FAQ pairs. It never grew. Repeated questions still ran the full agent.
- Production research is unanimous: vector similarity alone causes ~99% false positives at the typical thresholds (banking case study, MeanCache benchmarks). The "GRE required?" vs "GRE waived?" pattern is the canonical failure.
- We already run Qdrant. Adding Redis was unjustified overhead. A second Qdrant collection is free.
- The LLM judge adds ~150 ms but is still 5–10× faster than a full retrieve+generate cycle on a hit.

What this gave us:

- Channel-aware (web only — email never cached)
- Program-aware (hard filter prevents CS-PhD answers from serving MBA queries)
- TTL by class (volatile / semi / stable)
- Corpus-drift eviction via `retrieval_signature`
- Writes only when the agent already trusts the answer (`is_faithful` AND `confidence ≥ 0.80`)

For the full architecture and threshold reasoning, see [Architecture → Semantic Cache](../architecture/semantic-cache.md) and [Semantic Cache Research](semantic-cache.md).

---

### 6. Email auto-reply: deferred → shipped

**Proposal said:** "Future Work (Beyond Initial Scope)".

**Reality:** Shipped. `scripts/email_autoreply.py` polls IMAP every 30 s, runs the agent with `channel="email"`, and routes by confidence:

- `confidence ≥ SEND_THRESHOLD` (default 0.80) → SMTP send
- below → save to `[Gmail]/Drafts` for human review

**Why:** This is the actual coordinator pain point. The proposal's web-only chat would have been a strict subset of what's useful day-to-day. Email is where the volume lives.

Safety gates baked in: `DO_NOT_REPLY` blocklist, marks failed messages seen to break loops, preserves IMAP threading (`In-Reply-To` / `References`), optional `SMTP_BCC` audit copy.

---

### 7. Three channels, not one

**Plan:** API-only (FastAPI).

**Reality:** Web UI + CLI + Email. Each calls the same agent; the agent's `channel` field selects the system prompt (`SYSTEM_PROMPT` for web, `EMAIL_SYSTEM_PROMPT` for email — the latter polite-and-professional, no markdown, with auto-appended signature).

**Why:** A coordinator can't act on a Swagger doc. Each channel solves a different real workflow.

---

### 8. Deployment: Docker → systemd user services on a home server

**Plan:** `docker compose up`.

**Reality:** systemd user units with linger (`grad-qdrant`, `grad-api`, `grad-email`, `grad-runner`). Docker Compose still supported as an alternate, but the home-server reference deployment is native systemd.

**Why:**

- Self-hosted on user's Arch Linux home machine (16 GB) — no cloud spend.
- systemd handles restart, logging, dependencies cleanly. Docker on a home server adds an abstraction we don't need.
- linger keeps services running after logout. Survives reboots.
- Public access via Tailscale Funnel, free, stable URL — no domain or TLS to manage.

See [Operations → Deployment](../operations/deployment.md).

---

### 9. Continuous deployment: not in plan → GitHub Actions self-hosted runner

**Plan:** Nothing.

**Reality:** Push to `main` → home server pulls and restarts services in ~15–30 s. A GitHub Actions self-hosted runner runs `deploy/auto-update.sh` on every push.

**Why:** Editing prompts and tuning thresholds is constant. SSH-pull-restart by hand was the bottleneck. CD made the system genuinely iterative.

The runner is gated by:

- `auto-update.sh` refuses to deploy if the home server is on any branch other than `main` (prevents pulling into a feature branch by accident).
- `auto-update.sh` skips if there are uncommitted local changes (won't trample WIP).
- A health-check smoke test on `/api/health` after restart fails the workflow if the API doesn't come back up.

---

### 10. agent/tools.py never created

**Plan:** Tool-calling pattern with `agent/tools.py`.

**Reality:** No tools module. The CRAG flow is a fixed state machine — every node knows the next node. Tool selection adds indirection without benefit when there's nothing to choose between.

**Revisit when:** adding a capability that genuinely requires runtime tool selection — calendar lookup, live web search, multi-source routing where the agent picks which corpus to query.

---

### 11. evaluation/ split into three modules → one script

**Plan:** `evaluation/ragas_eval.py`, `evaluation/test_sets.py`, `evaluation/guardrails.py`.

**Reality:** `scripts/run_evaluation.py`. The `evaluation/` package is an empty placeholder.

**Why:** Splitting before having real eval data is premature. The interfaces aren't clear yet. When we have a CI gate and custom metrics, this will earn its split.

---

### 12. Added: `core/protocols.py` and `api/dependencies.py`

**Plan:** Didn't exist.

**Reality:** Five Protocol interfaces in `core/protocols.py` and a single DI container in `api/dependencies.py`. Every concrete class is wired in one place. Every component is swappable.

**Why:** The plan would have led to direct concrete-class imports across modules. Once you do that, swapping the cache or the LLM means touching half the codebase. The protocol layer is the single most important architectural decision in the project.

See [Developer Standards → SOLID](../developer/standards.md#solid-applied).

---

## Things still on the list

| Item | Status |
|---|---|
| WebSocket streaming | Not done. Sync POST is fine for current traffic. |
| Multilingual support | Not done. |
| RAGAS evaluation gate in CI | Script exists; not yet wired into deploy. |
| Few-shot examples in prompts | Need real student questions to anchor. |
| `tests/` directory | Protocols are the seam; tests will land there. |
| Cache hit-rate dashboard | Logs the events; no aggregation yet. |

These are deliberate deferrals, not oversights — see the standards doc for the "don't add features until needed" rule.
