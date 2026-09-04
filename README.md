# Graduate Admissions AI Assistant

An AI assistant that answers prospective graduate students' questions about admissions, programs, and requirements at The University of Southern Mississippi. Answers are grounded in the official Graduate Bulletin and every reply includes a source link.

Built to relieve graduate coordinators from answering the same questions by email all year.

## Features

- Corrective-RAG agent built with LangGraph: retrieves from the bulletin, checks whether the retrieved context is sufficient, validates the answer against the source, and falls back instead of guessing
- Hybrid retrieval (dense and sparse vectors) with cross-encoder reranking, backed by Qdrant
- Semantic answer cache gated by a distance threshold and an LLM judge, with TTLs by content type; time-sensitive questions are never cached
- Three channels: a USM-themed web chat, a terminal CLI, and an IMAP email auto-reply with a hard draft-only default
- Pluggable LLM through a single config value, Gemini 3.8 Flash by default

## Requirements

- Python 3.11 or 3.12
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Qdrant, either the native binary or Docker
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

## Quick start

```bash
git clone https://github.com/Saleep24/grad-assistant-honors
cd grad-assistant-honors
cp .env.example .env        # add your GEMINI_API_KEY
uv sync
```

Start Qdrant. Pick one:

```bash
# Docker
docker run -d -p 6333:6333 -v $(pwd)/data/qdrant_storage:/qdrant/storage qdrant/qdrant

# Native binary (no Docker needed), from https://github.com/qdrant/qdrant/releases
QDRANT__STORAGE__STORAGE_PATH=$(pwd)/data/qdrant_storage ./qdrant
```

Ingest the bulletin, then run the app:

```bash
uv run python scripts/ingest_documents.py --pdf data/bulletin.pdf --no-context
uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
```

Open http://localhost:8000 and ask a question.

If Qdrant is already set up, `./scripts/start_demo.sh` starts everything with one command and verifies the vector data and API key before launching.

## Usage

| Channel | Command |
|---|---|
| Web chat | `uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000` |
| Terminal CLI | `uv run python scripts/chat.py` |
| Email auto-reply | `uv run python scripts/email_autoreply.py` |

The email channel is draft-only by default: replies are saved to the mailbox drafts folder for human review. Nothing is ever sent unless `EMAIL_MODE=send` is set explicitly, and even then only answers above `SEND_THRESHOLD` confidence go out.

## Configuration

All configuration lives in `.env`. See [.env.example](.env.example) for every option with comments. The three that matter most:

| Key | Purpose |
|---|---|
| `LLM_MODEL` | Any LiteLLM model string, e.g. `gemini/gemini-3.8-flash` |
| `RETRIEVAL_MODE` | `rag` (Qdrant vector search) or `cag` (full document in context) |
| `EMAIL_MODE` | `draft` (default) or `send` |

## Evaluation

`scripts/run_evaluation.py` runs a question set from `data/processed/test_set.json` and reports answers, confidence, and retrieval context. RAGAS metrics are computed when the eval extra is installed.

## Documentation

The full handbook covers architecture, the codebase tour, deployment, and operations.

| Where | URL |
|---|---|
| Web chat | http://localhost:8000/ |
| Handbook | http://localhost:8000/docs/ |
| API reference (Swagger) | http://localhost:8000/api/swagger |

Build the docs site once with `uv run mkdocs build`, or browse the sources under [docs/](docs/).

## Project structure

```
src/grad_assistant/   # application source, see docs/developer/codebase.md
scripts/              # entry points: chat, ingest, evaluation, email, demo startup
docs/                 # MkDocs documentation site
deploy/               # systemd units and install scripts (currently inactive)
data/                 # bulletin sources and Qdrant storage (not committed)
```

## Contributing

Read the [developer standards](docs/developer/standards.md) before opening a PR. Branch from `main`, keep commits small and conventional, and never commit `.env`.

## About

Built as an honors research project (CSC 492H) at The University of Southern Mississippi. Not an official university service. License to be determined.
