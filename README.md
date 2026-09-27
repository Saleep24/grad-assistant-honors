# Graduate Admissions AI Assistant

An AI assistant that answers prospective graduate students' questions about admissions, programs, and requirements at The University of Southern Mississippi. Every answer is grounded in the official Graduate Bulletin and program pages, validated claim by claim against the retrieved text, and returned with a source link and a confidence score so the reader can verify it.

Built as an honors research project (CSC 492H) at The University of Southern Mississippi to relieve graduate coordinators from answering the same questions by email all year. Not an official university service.

- [Why this project exists](#why-this-project-exists)
- [System overview](#system-overview)
- [The agent pipeline in detail](#the-agent-pipeline-in-detail)
- [Retrieval](#retrieval)
- [The semantic answer cache](#the-semantic-answer-cache)
- [Data and ingestion](#data-and-ingestion)
- [Channels: web, CLI, email](#channels-web-cli-email)
- [API reference](#api-reference)
- [Technology stack](#technology-stack)
- [Configuration reference](#configuration-reference)
- [Setup and running](#setup-and-running)
- [Evaluation](#evaluation)
- [Testing and CI](#testing-and-ci)
- [Deployment and operations](#deployment-and-operations)
- [Project report](#project-report)
- [Research documentation](#research-documentation)
- [Project structure](#project-structure)
- [Known limitations and future work](#known-limitations-and-future-work)

## Why this project exists

Graduate coordinators spend a large part of the year answering the same admissions questions by email: GPA cutoffs, letters of recommendation, credit hours, deadlines, English proficiency requirements. The information already exists in the Graduate Bulletin, but students either cannot find it or want a direct answer.

A plain chatbot is the wrong tool for this: a wrong answer about an admission requirement is worse than no answer. So the research focus of this project is not "build a chatbot" but "build a question answering system that is allowed to say things only when it can prove them from the official text, and that says so honestly when it cannot." The three research threads are:

1. **Grounded generation with self-correction.** A Corrective-RAG agent that evaluates its own retrieval, validates its own answers against the source text, and falls back to an honest referral rather than guess.
2. **Safe semantic caching.** Answer caches based on embedding similarity alone produce confidently wrong answers (near-identical questions can demand opposite answers). This project designs and documents a cache that layers hard filters, a strict distance threshold, and an LLM judge so a cached answer is only reused when it is actually the same question. See [docs/research/semantic-cache.md](docs/research/semantic-cache.md).
3. **Operating a real service.** Multiple delivery channels (web, CLI, email), rate limiting, deployment on self-managed hardware, and a repeatable evaluation, rather than a notebook demo.

## System overview

The system has two halves: an offline ingestion pipeline that turns the Graduate Bulletin and program pages into a searchable index, and an online agent that answers questions from that index.

```mermaid
flowchart TD
    subgraph Offline ingestion
        PDF[Bulletin PDF / crawled pages] --> CH[Structure-aware chunker]
        CH --> CTX[LLM contextual enrichment]
        CTX --> EMB[Dense + sparse embeddings]
        EMB --> Q[(Qdrant: grad_assistant)]
    end
    subgraph Online agent per question
        U[Question] --> CL[classify]
        CL -->|SIMPLE| CACHE[cache_lookup]
        CL -->|MODERATE / COMPLEX| R[retrieve]
        CACHE -->|hit, judge approves| A[Answer]
        CACHE -->|miss| R
        R --> EV[evaluate context]
        EV -->|insufficient, retry once| R
        EV --> G[generate]
        G --> V[validate claims]
        V -->|faithful| CW[cache_write] --> A
        V -->|unfaithful| F[regenerate strictly or refer to Graduate School]
        F --> A
        Q -.top passages.-> R
        CACHEDB[(Qdrant: grad_cache)] <-.-> CACHE
        CW -.-> CACHEDB
    end
```

In one sentence per stage: the question is classified by complexity, checked against a semantic answer cache, answered from hybrid-retrieved bulletin passages only, validated claim by claim against those passages, and cached only if the system trusts the result.

A typical question makes about 5 LLM calls (classify, evaluate, generate, validate, plus the cache judge or follow-up condenser when they apply) and answers in roughly 6 to 24 seconds with Gemini 3.8 Flash. Cache hits return in well under a second.

## The agent pipeline in detail

The agent is a fixed state machine built with LangGraph ([src/grad_assistant/agent/graph.py](src/grad_assistant/agent/graph.py), [nodes.py](src/grad_assistant/agent/nodes.py)). There is no runtime tool selection; every question flows through the same auditable graph. The state carries the question, its classification, the retrieved passages, the answer, sources, confidence, and flags for sufficiency, faithfulness, and cache status.

**Nodes and routing:**

| Node | What it does |
|---|---|
| `classify` | LLM labels the question SIMPLE, MODERATE, or COMPLEX (defaults to MODERATE on unclear output). Only SIMPLE questions are eligible for the cache. |
| `cache_lookup` | Checks the semantic cache (see below). A hit ends the run immediately. |
| `retrieve` | Hybrid dense + sparse search, reranked, program-boosted. Builds the context string with each passage labeled `[Source n]`, numbers matching the source list, and resolves citation URLs (file:// sources are rewritten to the catalog page for the detected program, or the canonical catalog URL). |
| `evaluate` | LLM judges whether the retrieved context is sufficient to answer. If not, the graph retries retrieval once, then proceeds anyway with lowered confidence. |
| `generate` | Writes the answer from the retrieved context only, using a channel-specific system prompt (web vs email). On the web channel it also cites facts with inline [n] markers tied to the numbered sources and appends up to 3 follow-up questions answerable from the same context; markers that point at no returned source are stripped server-side, and follow-ups are web-only and never cached. With no context at all it skips straight to the referral answer at confidence 0.0. |
| `validate` | LLM checks every material factual claim (numbers, dates, costs, policies) against the context and returns a structured faithfulness verdict with the list of unsupported claims. |
| `cache_write` | Stores faithful, confident answers in the semantic cache. |
| `fallback` | On an unfaithful verdict, regenerates once under a stricter "use only exact information in the context" prompt and re-validates. If it still fails, returns an honest referral to the Graduate School office instead of a plausible guess. |

**Confidence score.** The confidence attached to every answer is additive and interpretable rather than a model logit: 0.40 baseline for having any context, +0.20 if the evaluator called the context sufficient, +0.05 to +0.15 depending on the top reranker score, +0.10 if validation passed (capped at 0.95), -0.20 if it failed. A regenerated answer that passes on the second try is fixed at 0.6; the final referral fallback is 0.2. This score gates both cache writes (minimum 0.80) and email auto-send (minimum 0.80), so only answers the system itself trusts are reused or sent.

**Conversations.** Follow-up questions are supported in the web chat. A regex first checks whether the message actually refers back to the conversation ("it", "that program", "what about..."); only then is the LLM asked to rewrite it into a standalone question using the last turns. Self-contained questions are never rewritten, which prevents the rewriter from drifting the topic. Conversation history is in-memory and bounded (5 turns per conversation, 500 conversations, LRU eviction).

## Retrieval

Retrieval is hybrid search over Qdrant followed by cross-encoder reranking ([src/grad_assistant/retrieval/hybrid.py](src/grad_assistant/retrieval/hybrid.py)):

1. **Candidate search.** The query is embedded two ways: a dense vector (Nomic Embed Text v1.5, 768 dimensions, run locally on CPU via fastembed) and a sparse learned-keyword vector (Qdrant BM42, `bm42-all-minilm-l6-v2-attentions`). Qdrant runs both searches server-side (20 candidates each) and fuses them with Reciprocal Rank Fusion. Dense vectors catch paraphrases ("How many recommenders do I need?"), sparse vectors catch exact terms ("CSC 898").
2. **Reranking.** A cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`) rescores all 20 candidates against the query jointly, which is far more accurate than embedding distance alone.
3. **Program boost.** If the question names a program ("the Psychology PhD"), passages matching that program's subject terms get +1.0 and passages matching subject and degree level get +2.5 on top of the reranker score. This fixed a class of failures where a CS PhD question was answered from the CS MS page.
4. The top 5 passages become the generation context, each labeled with the number of its source so the generator can cite it inline.

**CAG mode.** As a research comparison, the retriever can be swapped (config `RETRIEVAL_MODE=cag`) for Cache-Augmented Generation: the entire bulletin is loaded into the model's context window on every question, with no vector search at all. Both retrievers implement the same protocol, so the rest of the agent is unchanged. RAG is the default and what the evaluation numbers below refer to.

## The semantic answer cache

The cache ([src/grad_assistant/retrieval/semantic_cache.py](src/grad_assistant/retrieval/semantic_cache.py)) stores validated question and answer pairs in a second Qdrant collection (`grad_cache`) and reuses them for semantically equivalent future questions. The hard problem is false positives: "Is the GRE required?" and "Is the GRE waived?" embed almost identically but demand opposite answers. Published attempts that rely on embedding distance alone report false-positive rates near 99% at default thresholds. The design here layers five defenses:

1. **Routing.** Only SIMPLE-classified questions ever consult the cache.
2. **Hard filters.** Channel and detected program must match exactly, and the entry must not be expired. These are database-level filters, not similarity nudges, because tightly clustered embeddings cannot separate programs reliably.
3. **Strict distance gate.** Cosine distance must be at most 0.10, several times stricter than common library defaults.
4. **LLM judge.** Every candidate hit is confirmed by an LLM asked one question: does this cached answer fully and correctly answer the new question? It rejects different programs, different degree levels, and inverted intent. A near-exact match the judge rejects is evicted so it cannot keep matching.
5. **Write gating.** Only answers that passed faithfulness validation with confidence at least 0.80 are written. Questions under 15 characters and everything on the email channel are never cached.

**Freshness.** Each entry gets a TTL by content class: stable policy facts live 7 days, semester-dependent facts (test requirements, funding) 24 hours, and volatile facts (deadlines, tuition, "is the application still open", anything personal) are never cached at all. Each entry also records the IDs of the passages it was grounded in, so re-ingesting the corpus can evict exactly the answers whose sources changed.

The full design rationale, the library evaluation (why not GPTCache, redisvl, or LangChain's semantic cache), and the threshold tuning notes are in [docs/research/semantic-cache.md](docs/research/semantic-cache.md).

## Data and ingestion

**Corpus.** The 2025-2026 USM Graduate Bulletin (a single PDF, extracted with PyMuPDF) plus selected live program pages from usm.edu, currently indexed as 909 passages in Qdrant. The corpus is a snapshot; refreshing it is a deliberate re-ingestion step, not an automatic crawl.

**Chunking** ([src/grad_assistant/ingest/chunker.py](src/grad_assistant/ingest/chunker.py)). Structure-aware, three tiers: split on markdown headers first, then on paragraphs up to 500 words with a 50-word overlap carried between chunks, then on sentences if a single paragraph is still too long. Each chunk keeps its source URL, page title, and section header.

**Contextual enrichment** ([contextualizer.py](src/grad_assistant/ingest/contextualizer.py)). Following Anthropic's contextual retrieval technique, an LLM writes a 2 to 3 sentence preamble for each chunk at ingestion time (which document, which program, what topic), and the preamble is embedded together with the chunk. This disambiguates passages like a requirements list that never names its program. It costs one LLM call per chunk at ingestion, zero at query time, and can be skipped with `--no-context` for a free-tier-friendly ingest.

**Indexing** ([embedder.py](src/grad_assistant/ingest/embedder.py), [store.py](src/grad_assistant/ingest/store.py)). Every chunk is stored in the `grad_assistant` collection with a named 768-dimension dense vector (cosine) and a named sparse vector, plus a payload carrying the enriched text, the raw text, and the source metadata used for citations. Embeddings run locally on CPU; no embedding API is called.

**Crawling** ([src/grad_assistant/crawl/](src/grad_assistant/crawl/)). Crawl4AI drives a headless browser, converts pages to markdown, strips navigation, footers, and scripts, and stays within usm.edu (bounded depth 3, 200 pages). A separate catalog scraper collects program pages from catalog.usm.edu for CAG mode.

## Channels: web, CLI, email

The same agent serves three channels; the channel selects the system prompt and the caching rules.

**Web chat** ([src/grad_assistant/api/static/index.html](src/grad_assistant/api/static/index.html)). A single self-contained page, vanilla JS and CSS, no framework or build step; the only libraries are vendored copies of marked and DOMPurify for markdown. What it does today:

- Conversation sidebar with per-browser chat history (localStorage, nothing stored server-side): new chat, rename, delete, and clear all.
- Answers stream in as they generate, with a stop button and smart autoscroll: the view stays pinned to the bottom until you scroll up, then a jump-to-latest button appears.
- Full markdown rendering (tables, lists, code), sanitized before it touches the DOM.
- Inline [n] citation markers in the answer link to numbered source chips, with a collapsible sources panel and a grounding-confidence bar.
- Up to 3 follow-up question chips grounded in the retrieved context; clicking one asks it in the same conversation.
- Message actions: copy, regenerate, edit a question back into the composer, and thumbs feedback with a report-as-incorrect option (negative feedback on a cached answer evicts it).
- Download the conversation as a markdown file.
- A staged progress indicator that mirrors the real pipeline (searching, reading, checking), starter suggestion chips, light and dark themes, the product mark, and a visible disclaimer. Rendering is XSS-safe and screen-reader friendly (ARIA live region).

**Terminal CLI** (`scripts/chat.py`). Interactive REPL that also prints per-question diagnostics: confidence, LLM call count, and token usage.

**Email auto-reply** (`scripts/email_autoreply.py`). Polls an IMAP inbox every 30 seconds for unseen mail, runs each email's subject and body through the agent, and then applies a two-level safety gate:

- By default (`EMAIL_MODE=draft`) nothing is ever sent. Replies are placed in the mailbox's Drafts folder for a human to review and send.
- Only with `EMAIL_MODE=send` set explicitly, and only for answers with confidence at or above `SEND_THRESHOLD` (0.80), is a reply sent directly (STARTTLS, correct threading headers, optional BCC for audit). Below the threshold it still drafts. The SMTP sender class refuses to transmit in any other mode at the code level, not just by configuration.

A blocklist skips no-reply and mailer-daemon senders, and every processed email is marked seen even on failure so a crash cannot burn API quota in a retry loop.

## API reference

FastAPI app ([src/grad_assistant/api/](src/grad_assistant/api/)), interactive Swagger docs at `/api/swagger`.

| Route | Method | Purpose |
|---|---|---|
| `/api/health` | GET | Liveness probe, returns `{"status": "ok"}` |
| `/api/chat` | POST | Main Q&A. Takes `message` and optional `conversation_id`, returns answer, `follow_ups`, sources, confidence, conversation_id, answer_id |
| `/api/chat/stream` | POST | Same contract over SSE: stage and draft-token events, then the validated final answer |
| `/api/feedback` | POST | Records a thumbs or report verdict on an answer; negative feedback on a cached answer evicts the cache entry |
| `/api/admin/analytics` | GET | Aggregated question-log analytics (admin token required, rate limited) |
| `/api/admin/ensure-collection` | POST | Creates the RAG corpus collection (admin) |
| `/api/admin/ensure-cache` | POST | Creates the cache collection (admin) |
| `/admin` | GET | The analytics dashboard page |
| `/` | GET | The web chat page |
| `/docs/` | GET | The built MkDocs handbook |

Hardening: the per-IP sliding-window rate limit (20 requests per minute, 429 beyond it) covers chat, streaming, feedback, and every admin endpoint as one shared budget per IP; chat messages are also capped at 2,000 characters (413) and empty messages rejected (422). Admin endpoints require an `X-Admin-Token` header compared in constant time against `ADMIN_TOKEN`; if no token is configured they return 503 rather than failing open. Every request is logged with method, path, status, and duration through structlog. CORS is currently open and marked to be tightened for production.

## Technology stack

| Concern | Choice | Notes |
|---|---|---|
| Language | Python 3.11 or 3.12 | 3.13 breaks a dependency build |
| Agent orchestration | LangGraph | Fixed state machine, 8 nodes |
| LLM access | LiteLLM | Provider-agnostic; Gemini 3.8 Flash is the shipped default, Ollama/Anthropic/OpenAI work by changing one env var; a direct client for Meta's Llama API exists as an alternative provider |
| Vector database | Qdrant | Two collections: corpus and answer cache; server-side hybrid fusion (RRF) |
| Dense embeddings | nomic-embed-text-v1.5 (768d) | Local CPU inference via fastembed, no API |
| Sparse embeddings | Qdrant BM42 | Learned keyword weights, local via fastembed |
| Reranker | ms-marco-MiniLM-L-6-v2 cross-encoder | Via sentence-transformers, about 66 MB |
| PDF extraction | PyMuPDF | |
| Web crawling | Crawl4AI | Headless browser to markdown |
| API | FastAPI + Uvicorn | |
| Config | pydantic-settings | Everything via `.env`, documented in `.env.example` |
| Logging | structlog | Structured key-value events |
| Evaluation | RAGAS (optional extra) | Faithfulness, answer relevancy, context precision/recall |
| Tests and lint | pytest, ruff | Plus a Node harness for the web UI |
| Docs | MkDocs Material | Served by the app at `/docs/` |
| Packaging | uv + hatchling | `uv sync` reproduces the environment from the lockfile |

Resilience details worth noting: all LLM calls retry up to 4 times with exponential backoff on rate limits and server errors (honoring `Retry-After`), JSON responses are parsed defensively (code fences stripped, first JSON object extracted, keyword fallback if parsing fails), and every component (LLM, embedder, store, reranker, retriever, cache, judge) is defined as a Python Protocol and dependency-injected, which is what makes the RAG/CAG swap and the no-op cache switch one-line changes.

## Configuration reference

Everything is set in `.env` (see [.env.example](.env.example) for the full annotated list). The ones that matter most:

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | required | Or another provider's key matching `LLM_MODEL` |
| `LLM_MODEL` | `gemini/gemini-3.8-flash` | Any LiteLLM model string; `meta/...` routes to the direct Meta client |
| `RETRIEVAL_MODE` | `rag` | `rag` (Qdrant hybrid search) or `cag` (whole document in context) |
| `CANONICAL_SOURCE_URL` | catalog.usm.edu | Public URL that file:// citations are rewritten to |
| `CACHE_ENABLED` | `true` | Kill switch for the semantic cache |
| `CACHE_DISTANCE_THRESHOLD` | `0.10` | Max cosine distance for a cache hit |
| `CACHE_MIN_CONFIDENCE_TO_WRITE` | `0.80` | Answers below this are never cached |
| `CHAT_RATE_LIMIT_PER_MINUTE` | `20` | Per-IP limit on `/api/chat` |
| `CHAT_MAX_MESSAGE_LENGTH` | `2000` | Character cap per message |
| `ADMIN_TOKEN` | unset | Admin endpoints stay disabled (503) until set |
| `EMAIL_MODE` | `draft` | `send` enables auto-send, gated by `SEND_THRESHOLD` (0.80) |

## Setup and running

Requirements: Python 3.11 or 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/), Qdrant (native binary or Docker), a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) (free tier works but is rate limited; the agent makes about 5 LLM calls per question), macOS or Linux, about 3 GB of disk for dependencies and models.

```bash
git clone https://github.com/Saleep24/grad-assistant-honors
cd grad-assistant-honors
cp .env.example .env      # then set GEMINI_API_KEY, LLM_MODEL, RETRIEVAL_MODE=rag
uv sync                   # 5 to 10 minutes the first time
```

Start Qdrant, either way:

```bash
# Docker
docker run -d -p 6333:6333 -v $(pwd)/data/qdrant_storage:/qdrant/storage qdrant/qdrant

# Native binary, from https://github.com/qdrant/qdrant/releases
QDRANT__STORAGE__STORAGE_PATH=$(pwd)/data/qdrant_storage ./qdrant
```

Ingest the bulletin (3 to 10 minutes; embedding models download on first run), optionally add live program pages, then run the app:

```bash
uv run python scripts/ingest_documents.py --pdf "data/2025-2026 complete Graduate Bulletin.pdf" --no-context

uv run python scripts/ingest_web_pages.py \
  "https://www.usm.edu/graduate-programs/computer-science.php" \
  "https://www.usm.edu/graduate-programs/computer-science-phd.php"

uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
```

Open http://localhost:8000. Once set up, `./scripts/start_demo.sh` is the one-command start: it launches Qdrant if needed, verifies the indexed data and API key, and starts the web app, failing loudly if anything is wrong.

To refresh the corpus later: download the new bulletin into `data/`, re-run the ingest script, and clear the answer cache so nothing grounded in the old text survives (`curl -X DELETE localhost:6333/collections/grad_cache`).

## Evaluation

The committed test set at [data/eval/test_set.json](data/eval/test_set.json) holds 25 questions with ground-truth answers, deliberately spanning easy and adversarial cases:

| Category | Count | Tests |
|---|---|---|
| factual_cs | 5 | Single-fact lookups about the CS programs |
| policy | 5 | University-wide graduate policies (time limits, transfer credit, committee votes) |
| multihop_cs | 4 | Answers requiring facts combined across passages |
| international | 3 | TOEFL/IELTS and assistantship rules |
| other_program | 3 | Nursing DNP, Psychology, MBA, to test breadth beyond CS |
| ambiguous | 2 | Underspecified questions ("What are the requirements?") |
| time_sensitive | 2 | Deadlines and tuition, which must never be cached |
| out_of_scope | 1 | Questions the system should decline |

Run it with `uv run python scripts/run_evaluation.py` (real LLM calls, roughly 5 per question). With the eval extra installed (`uv sync --extra eval`), RAGAS metrics (faithfulness, answer relevancy, context precision, context recall) are computed automatically.

**Latest recorded full run** (September 4, 2026, Gemini 3.8 Flash, RAG mode, clean cache, manually scored against ground truth): 21 of 25 fully correct, with the remaining 4 split between honest declines and partial answers with accurate caveats; no confidently wrong answers. Mean latency 12.7 s, median 11.1 s, range 6.2 to 23.6 s. The run also surfaced the current research findings: retrieval sometimes picks a program-specific rule over the general policy when both exist (scope precedence), and the confidence score compresses into a narrow 0.60 to 0.85 band, limiting its usefulness as a send threshold. Scope precedence has since been fixed (answers now state both scopes when they differ, #41); calibration remains open (#40).

## Testing and CI

```bash
uv run pytest tests/ -q        # 142 tests, no network or API keys needed
uv run ruff check src/ scripts/ tests/
```

Both run on every pull request and push to main via GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)). Coverage by area: API hardening (admin auth, rate limit, message caps), cache policy (TTL classes, what is never cacheable), conversation store and follow-up rewrite gating, citation marker stripping and follow-up parsing, the email send gate (the sender refuses to transmit in draft mode at the code level), LLM JSON parsing and retry behavior, program matching and citation URLs, and the web UI itself, driven through a Node DOM harness (308 assertions covering rendering, XSS escaping, streaming, conversation management, and error paths).

## Deployment and operations

The reference deployment is systemd user services on self-managed hardware, no cloud dependency: `deploy/install.sh` installs Qdrant plus three units (`grad-qdrant`, `grad-api`, `grad-email`) and enables lingering so they survive logout. Public access goes through Tailscale Funnel, which provides a stable HTTPS URL for free. Docker Compose and low-cost cloud options are documented as alternatives in [docs/operations/deployment.md](docs/operations/deployment.md).

Continuous deployment (push to main goes live in about 30 seconds via a self-hosted GitHub Actions runner and an idempotent `auto-update.sh`) is built and documented but currently disabled, because the runner hardware is no longer under our control; re-enabling it on new hardware is tracked as issue #12. The day-2 runbook (health checks, common failures, cache operations, full configuration tables) is at [docs/operations/runbook.md](docs/operations/runbook.md).

## Project report

The written report covers the project in nine sections. Section by section:

1. **Introduction and Project Objectives** - the coordinator email problem, why a plain chatbot is the wrong tool, and the three research threads: grounded generation with self-correction, safe semantic caching, and operating a real service.
2. **System Requirements** - functional requirements (grounded answers, citations, validation, three channels, gated email) and the non-functional baseline: Python 3.11/3.12, Qdrant, a Gemini key, local CPU embeddings, about 3 GB of disk.
3. **System Architecture and Design** - the offline/online split, the 8-node LangGraph CRAG state machine, the additive confidence score, and the protocol-driven composition that makes the provider, retrieval, and cache swaps one-line changes.
4. **Knowledge Base and Data Preparation** - the 813-page 2025-2026 Graduate Bulletin plus crawled program pages, three-tier structure-aware chunking, LLM contextual enrichment, and dual dense/sparse indexing into 909 passages.
5. **RAG and AI Implementation** - hybrid retrieval with RRF fusion, cross-encoder reranking and program boosting, claim-level validation with a strict-regeneration fallback, and the five-layer semantic cache.
6. **System Implementation Details** - FastAPI structure, SSE streaming design, rate limiting and hardening, observability, and the systemd deployment.
7. **User Interface and System Operation** - the web chat, CLI diagnostics, the draft-first email worker with its pilot plan, and day-2 operations.
8. **Testing and Performance Evaluation** - the test suite and CI, the 25-question evaluation set, and the recorded results: 21 of 25 correct with no confidently wrong answers, mean latency 12.7 s.
9. **Discussion and Future Work** - what the design got right, honest limitations, and the ordered list of next steps.

## Research documentation

The full handbook is served by the app at http://localhost:8000/docs/ (build once with `uv run mkdocs build`) and lives in [docs/](docs/). For readers evaluating the research, start here:

| Document | What it covers |
|---|---|
| [docs/research/original-proposal.md](docs/research/original-proposal.md) | The university-facing proposal: goals, expected impact, evaluation plan |
| [docs/research/original-plan.md](docs/research/original-plan.md) | The April 2026 technical plan as written before implementation |
| [docs/research/deviations.md](docs/research/deviations.md) | Plan vs reality: every deviation from the plan with the reason (reranker choice, BM42 over a separate BM25 service, CAG mode, the semantic cache design, shipping email early, systemd over Docker) |
| [docs/research/semantic-cache.md](docs/research/semantic-cache.md) | The semantic cache research: false-positive problem, library evaluation, threshold tuning, TTL design, explicit non-choices |
| [docs/architecture/](docs/architecture/) | Current-state architecture: overview, retrieval, semantic cache |
| [docs/developer/codebase.md](docs/developer/codebase.md) | Guided tour of the source tree |

## Project structure

```
src/grad_assistant/
  agent/        # LangGraph state machine: graph, nodes, prompts
  retrieval/    # hybrid retriever, reranker, CAG, semantic cache, cache judge/policy, program matching
  ingest/       # chunker, contextualizer, embedder, Qdrant store
  crawl/        # Crawl4AI crawler, markdown cleaning, PDF extraction
  api/          # FastAPI app, routes, middleware, conversations, DI container, web UI
  email/        # IMAP inbox, draft composer, gated SMTP sender
  providers/    # direct Meta Llama API client
  core/         # models, protocols, JSON parsing, exceptions
  llm.py        # LiteLLM provider with retry and usage tracking
  config.py     # pydantic-settings, everything via .env
scripts/        # entry points: chat, ingest, crawl, evaluation, email worker, demo startup
tests/          # 142 pytest tests plus a Node harness (308 assertions) for the web UI
data/eval/      # committed 25-question evaluation set
docs/           # MkDocs handbook: architecture, research, operations, developer
deploy/         # systemd units, installer, auto-update script (CD currently disabled)
data/           # bulletin sources and Qdrant storage (not committed)
```

## Known limitations and future work

Tracked as open GitHub issues:

- The confidence score is interpretable but uncalibrated against measured accuracy, and clusters in a narrow band (#40).
- The corpus is the 2025-2026 bulletin; migration to the 2026-2027 edition is planned (#35).
- Program citations resolve to an exact catalog page only for a fixed list of mapped programs; moving them all to catalog pages, backed by an automated link checker, is planned (#69).
- The Node UI harness does not yet exercise the browser DOMPurify sanitizing layer (#70).
- Inline [n] citation markers are stripped when they point at no returned source, but their placement against the passage they cite is not yet validated (#90).
- Continuous deployment is disabled until it can run on hardware we control (#12).

## Contributing

Read the [developer standards](docs/developer/standards.md) before opening a PR. Branch from `main`, keep commits small and conventional, and never commit `.env`. CI runs lint and tests on every pull request.

## About

Built by Saleep Shrestha as an honors research project (CSC 492H) at The University of Southern Mississippi. Not an official university service; answers can contain errors and the Graduate School office remains the authority. License to be determined.
