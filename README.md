# Graduate Admissions AI Assistant

An AI chatbot that answers prospective graduate students' questions about USM admissions, programs, deadlines, and requirements — grounded in the official Graduate Bulletin. Designed to relieve graduate coordinators from repetitive email triage.

The system reaches students through three channels:

- **Web UI** (USM-themed chat page served by the API)
- **Interactive CLI** (terminal REPL for testing)
- **Email auto-reply** (IMAP poller that drafts or sends replies based on confidence)

## Documentation

The full handbook — architecture, developer standards, research notes, deployment, runbook — is hosted by the API itself.

| Where | URL (after running the API) |
|---|---|
| Project docs (this) | `http://localhost:8000/docs/` |
| Interactive API (Swagger) | `http://localhost:8000/api/swagger` |
| Web UI | `http://localhost:8000/` |

To browse the docs sources without running the API, look under [`docs/`](docs/) or run `uv run mkdocs serve`.

## Quick start

```bash
git clone https://github.com/Saleep24/grad-assistant-honors && cd grad-assistant-honors
cp .env.example .env && nano .env             # fill in GEMINI_API_KEY, etc.
uv sync                                        # install Python deps (~5-10 min first time)
docker run -d -p 6333:6333 -v $(pwd)/data/qdrant:/qdrant/storage qdrant/qdrant
uv run python scripts/ingest_documents.py --pdf data/bulletin.pdf --no-context
uv run mkdocs build                            # build the docs site
uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
# → http://localhost:8000  (chat)
# → http://localhost:8000/docs/  (handbook)
# → http://localhost:8000/api/swagger  (OpenAPI)
```

For a production setup with auto-restarting services and CD from `git push`, see [Operations → Deployment](docs/operations/deployment.md).

## Architecture (one paragraph)

A LangGraph **Corrective-RAG agent** with 8 nodes — `classify → cache_lookup → retrieve → evaluate → generate → validate → cache_write/fallback`. Two retrieval strategies (hybrid RAG via Qdrant, full-document CAG) plug in through a single `Retriever` protocol; the agent doesn't change between them. A **semantic Q→A cache** (separate Qdrant collection) sits in front, gated by a strict cosine-distance threshold **and** an LLM judge that decides whether the cached answer truly answers the new question. The cache writes only after `validate` confirms the answer is faithful and confidence ≥ 0.80, never for email channel, never for time-sensitive content. LLM is pluggable via `LLM_MODEL` — Gemini 3.8 Flash by default via LiteLLM (free tier: roughly 10-15 requests/min, ~5 LLM calls per question, 429s retried with backoff), Meta Llama through a direct httpx provider, or anything else LiteLLM speaks (Anthropic / OpenAI / Ollama).

For the full diagram, the 8-node table, and the SOLID seams: [Architecture → Overview](docs/architecture/overview.md).

## Key directories

```
grad-assistant/
├── src/grad_assistant/      # source — see docs/developer/codebase.md for the tour
├── docs/                    # documentation site (MkDocs Material)
├── scripts/                 # CLI entry points (chat, ingest, email_autoreply, …)
├── deploy/                  # systemd units + auto-update.sh + install.sh
├── .github/workflows/       # CI / CD self-hosted runner
├── pyproject.toml           # uv-managed deps
├── mkdocs.yml               # docs site config
└── .env.example             # canonical config template
```

## Contributing

Read [Developer Standards](docs/developer/standards.md) before opening a PR. The protocol layer is the single most important architectural decision in the project — most "where do I add this?" questions are answered there.

## License

TBD
