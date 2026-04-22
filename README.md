# Graduate Admissions AI Assistant

An intelligent chatbot that handles prospective graduate student inquiries — degree requirements, admissions processes, deadlines, and program details — so graduate coordinators don't have to reply to thousands of repetitive emails.

## Architecture

```
┌──────────────────────────────────────────────────────┐
│                   Frontend / API                      │
│         FastAPI + WebSocket (or email gateway)        │
└──────────────────┬───────────────────────────────────┘
                   │
┌──────────────────▼───────────────────────────────────┐
│              Agentic RAG Orchestrator                 │
│                  (LangGraph)                          │
│                                                      │
│  ┌─────────┐  ┌──────────┐  ┌─────────────────────┐ │
│  │ Router  │→ │ Retriever│→ │ Corrective Evaluator│ │
│  │(adaptive│  │(hybrid)  │  │ (CRAG pattern)      │ │
│  │ RAG)    │  │          │  │                     │ │
│  └─────────┘  └──────────┘  └─────────────────────┘ │
└──────────────────────────────────────────────────────┘
                   │
        ┌──────────┼──────────┐
        ▼          ▼          ▼
   ┌─────────┐ ┌───────┐ ┌──────────┐
   │Qdrant / │ │BM25   │ │Cached    │
   │PgVector │ │(tantivy│ │Context   │
   │(dense)  │ │/elastic│ │(handbook │
   │         │ │)      │ │FAQ, etc.)│
   └─────────┘ └───────┘ └──────────┘
```

## Why Not Plain RAG

Basic RAG (embed chunks, retrieve top-k, generate) fails here because:

- Student questions are often **multi-part** ("What's the GRE requirement for CS PhD and do you waive it for international students with X?")
- University content is **relational** (deadlines depend on program, which depends on department, which has its own policies)
- Students need **precise, authoritative answers** — hallucinations about deadlines or requirements are unacceptable

## Core Design Decisions

### 1. Agentic RAG with CRAG Pattern

Not a static pipeline. The agent *decides* whether to retrieve, which sources to hit, and whether the retrieved docs actually answer the question. If retrieval confidence is low, it reformulates the query or falls back to broader search.

### 2. Hybrid Retrieval: Dense + BM25 + ColBERT Reranking

- **Dense embeddings** catch semantic similarity
- **BM25** catches exact terms (program names, course codes, specific deadlines)
- **ColBERT reranker** (via RAGatouille) gives fine-grained token-level matching as final pass

University content is full of specific jargon where keyword match matters.

### 3. Anthropic's Contextual Retrieval

Before embedding, each chunk gets a preamble like *"This chunk is from the MS Computer Science admission requirements page, specifically the section on GRE scores."* This reduces failed retrievals by 49%.

### 4. Cache-Augmented Generation (CAG) for Stable Content

Handbooks, degree requirements, FAQ pages rarely change. Pre-load these into the LLM context with KV caching — skip retrieval entirely for common questions. Fast path for ~60% of queries.

### 5. Crawl4AI for Data Ingestion

University websites are messy (inconsistent HTML, JS-rendered catalogs, nested PDFs). Crawl4AI handles JS rendering, outputs clean markdown, and adapts to layout changes.

## Agent Flow

```
START → classify_query
            │
    ┌───────┼────────┐
    ▼       ▼        ▼
  simple  moderate  complex
  (CAG)   (single   (multi-step
   │      retrieve)  agentic)
   │       │         │
   │       ▼         ▼
   │    retrieve → evaluate_docs
   │       │         │
   │       │    ┌────┼────┐
   │       │    ▼         ▼
   │       │  sufficient  insufficient
   │       │    │         │
   │       │    │    reformulate_query
   │       │    │         │
   │       │    │         ▼
   │       │    │      retrieve (retry)
   │       │    │         │
   │       ▼    ▼         ▼
   └────→ generate_answer
              │
              ▼
         validate_answer (faithfulness check)
              │
         ┌────┼────┐
         ▼         ▼
       pass      fail → regenerate with stricter grounding
         │
         ▼
       RESPOND
```

## Project Structure

```
grad-assistant/
├── pyproject.toml
├── src/
│   └── grad_assistant/
│       ├── __init__.py
│       ├── config.py                 # All config via pydantic-settings
│       ├── crawl/
│       │   ├── crawler.py            # Crawl4AI wrapper, university-specific
│       │   ├── pdf_extractor.py      # PDF handbook parsing
│       │   └── cleaning.py           # HTML → markdown, dedup, section detection
│       ├── ingest/
│       │   ├── chunker.py            # Semantic chunking with overlap
│       │   ├── contextualizer.py     # Anthropic contextual retrieval enrichment
│       │   ├── embedder.py           # Embedding pipeline (batch, async)
│       │   └── store.py              # Vector DB + BM25 index writes
│       ├── retrieval/
│       │   ├── hybrid.py             # Dense + BM25 fusion (RRF)
│       │   ├── reranker.py           # ColBERT reranking via RAGatouille
│       │   └── cache.py              # CAG: cached context for stable content
│       ├── agent/
│       │   ├── graph.py              # LangGraph state machine
│       │   ├── nodes.py              # Router, retriever, evaluator, generator
│       │   ├── tools.py              # Agent tools (search, calendar lookup, etc.)
│       │   └── prompts.py            # System prompts, few-shot examples
│       ├── evaluation/
│       │   ├── ragas_eval.py         # RAGAS metrics pipeline
│       │   ├── test_sets.py          # Synthetic + curated Q&A pairs
│       │   └── guardrails.py         # Output validation, hallucination checks
│       └── api/
│           ├── app.py                # FastAPI application
│           ├── routes.py             # Chat, admin, health endpoints
│           └── middleware.py         # Rate limiting, logging, auth
├── scripts/
│   ├── crawl_university.py           # One-off crawl job
│   ├── ingest_documents.py           # Full ingestion pipeline
│   └── run_evaluation.py             # Eval harness
├── tests/
│   ├── test_retrieval.py
│   ├── test_agent.py
│   └── test_e2e.py
└── docker-compose.yml                # Qdrant + app + monitoring
```

## What Makes This Exceptional

1. **Self-correcting retrieval** — evaluates relevance and retries, doesn't just return whatever it finds
2. **Hybrid search with reranking** — three-stage retrieval catches what any single method misses
3. **Contextual chunk enrichment** — each chunk carries its own context, not just raw text
4. **Adaptive routing** — simple questions get instant cached answers, complex ones get full agent treatment
5. **Faithfulness validation** — every answer is checked against source docs before responding
6. **Structured evaluation** — RAGAS metrics in CI, not just vibes
7. **Proper guardrails** — says "I don't know, please contact [coordinator email]" rather than hallucinating

## Retrieval Modes

The system supports two retrieval strategies, switchable via the `RETRIEVAL_MODE` env var. The agent, API, and CLI are identical in both modes — only the retriever implementation changes (thanks to the `Retriever` protocol).

### RAG Mode (`RETRIEVAL_MODE=rag`)

Full pipeline for multi-source knowledge bases. Requires Qdrant.

```
question → embed → hybrid search (dense + sparse) → rerank → top-5 chunks → LLM
```

Use when:
- You have many source documents (crawled pages + PDFs + handbooks)
- Total content exceeds the LLM's context window
- You need precise retrieval over a large corpus

### CAG Mode (`RETRIEVAL_MODE=cag`)

Cache-Augmented Generation. Loads a single source document once at startup and serves it whole on every query. **No Qdrant, no embedder, no reranker.**

```
question → full document as context → LLM
```

Use when:
- You have one bounded source (e.g., the graduate program bulletin PDF)
- The source fits in the LLM's context window (Llama 4 Maverick = 128K tokens, ~500K chars)
- You want the simplest possible deployment — just the API + an LLM

**Configuration:**

```bash
# .env
LLM_MODEL=meta/Llama-4-Maverick-17B-128E-Instruct-FP8
LLAMA_API_KEY=your_llama_api_key
LLM_BASE_URL=
RETRIEVAL_MODE=cag
CAG_SOURCE_PATH=data/bulletin.pdf
```

**Switching modes is a one-line env var change.** No code changes. The agent graph, API routes, and CLI all work identically in both modes because they depend on the `Retriever` protocol, not any concrete implementation.

## Web UI

A USM-themed single-page chat interface is served directly by the FastAPI app at `/`.

```bash
uv run uvicorn grad_assistant.api.app:create_app --factory --host 0.0.0.0 --port 8000
# Open http://localhost:8000 in your browser
```

Features:
- USM black + gold brand styling (mock header, nav, footer)
- Suggestion chips for common questions
- Markdown rendering in responses (links, lists, bold)
- Source citation with clickable links
- Confidence indicator per answer

To embed inside usm.edu as a widget later, the page's chat panel (`<div class="chat">`) is self-contained and can be iframe'd or lifted into any USM template.

## Email Integration

The `scripts/email_autoreply.py` runner polls a coordinator inbox and drafts responses to prospective student emails. **It saves drafts to the Drafts folder — nothing is auto-sent.** A human coordinator reviews and clicks send.

### Architecture

```
┌─────────────┐     ┌──────────┐     ┌─────────────┐     ┌──────────┐
│  IMAP inbox │ →   │  Agent   │  →  │ Confidence  │  →  │  Drafts  │
│  (unseen)   │     │  (CRAG)  │     │  gate       │     │  folder  │
└─────────────┘     └──────────┘     └─────────────┘     └──────────┘
                                            │
                                            ↓ (below threshold)
                                     leave for manual reply
```

### Setup

```bash
# Add to .env
IMAP_HOST=imap.gmail.com
IMAP_USER=graduatestudies@usm.edu
IMAP_PASSWORD=<app-specific-password>
CONFIDENCE_THRESHOLD=0.75  # only draft replies above this
POLL_INTERVAL=300          # seconds between inbox polls
```

### Run

```bash
uv run python scripts/email_autoreply.py
```

### Safety design

- **Drafts only** — no direct sending. Coordinator review required.
- **Confidence gate** — low-confidence answers are skipped entirely
- **Mark-seen after draft** — if anything fails (network, LLM timeout), the email stays unread and gets retried
- **Reply threading** — preserves `In-Reply-To` / `References` headers so the draft lands in the same conversation thread in the coordinator's mail client
- **Human signature in drafts** — every draft body ends with "This reply was drafted by the USM Graduate Admissions Assistant (AI). Please review before sending." as a safety net

### Future options

Swap `ImapInbox` for:
- `GmailApiInbox` (OAuth-based, no app passwords needed)
- `ExchangeInbox` (EWS / Microsoft Graph for university Exchange)
- Webhook receiver (mail gateway pushes to a FastAPI route)

The `fetch_unseen() / mark_seen()` interface is all the orchestrator depends on.

## Interactive CLI

Ask questions from a terminal REPL — shows answers, sources, and token usage.

```bash
uv run python scripts/chat.py
```

Example session in CAG mode:

```
╭────────────────────────────────────────────────────╮
│ Graduate Admissions Assistant                      │
│ Model: meta/Llama-4-Maverick-17B-128E-Instruct-FP8 │
│ Mode:  CAG                                         │
│ Context: 46,400 chars (~11,600 tokens)             │
│ Type a question, or 'exit' / 'quit' to leave.     │
╰────────────────────────────────────────────────────╯

> What are the CS PhD admission requirements?

╭──────── Answer ────────╮
│ The PhD in CS requires │
│ a completed master's   │
│ degree, minimum GPA of │
│ 3.5, and three letters │
│ of recommendation...   │
╰────────────────────────╯
Sources:
  • file:///.../data/bulletin.pdf
Confidence: 0.80 | LLM calls: 4 | Tokens: 27599 (prompt 27194 + completion 405)
```

Type `exit`, `quit`, or Ctrl+D to leave.

## Tech Stack

| Layer | Technology | Why |
|-------|-----------|-----|
| Orchestration | LangGraph | Purpose-built for stateful agent graphs with cycles |
| LLM | Claude (Anthropic) | Best for grounded, instruction-following generation |
| Embeddings | Nomic Embed Text V2 / Cohere embed-v4 | Best quality-to-cost ratio for academic content |
| Vector DB | Qdrant | Fast, supports hybrid search natively, easy to self-host |
| BM25 | rank-bm25 / Qdrant sparse vectors | Keyword matching for specific terms |
| Reranker | RAGatouille (ColBERT) | Token-level matching, strong out-of-domain |
| Crawling | Crawl4AI | JS rendering, adaptive selectors, clean markdown output |
| PDF Parsing | PyMuPDF | Fast, reliable extraction from program handbooks |
| API | FastAPI | Async, typed, WebSocket support |
| Evaluation | RAGAS + DeepEval | Metrics + CI/CD integration |
| Monitoring | Structlog + LangSmith | Structured logging + LLM trace observability |

## Build Order

1. Crawl + ingest pipeline (get the data in, cleaned, chunked, embedded)
2. Hybrid retrieval (dense + BM25 + reranker working end-to-end)
3. Agent graph (LangGraph orchestration with CRAG pattern)
4. API layer (FastAPI with chat endpoint)
5. Evaluation (RAGAS + curated test set)
6. Email integration (auto-reply gateway — later phase)

## License

TBD
