# Getting Started

Goal: a working chat session in the terminal in 10–15 minutes (mostly waiting on `uv sync` and the first model downloads).

## Prerequisites

- **Python 3.11 or 3.12** (3.13+ breaks `lxml` compile)
- **uv** ([install](https://docs.astral.sh/uv/getting-started/installation/))
- **Docker** OR a native Qdrant binary
- A Gemini API key from <https://aistudio.google.com/apikey>. The free tier works but is rate limited (roughly 10-15 requests/min; the agent makes ~5 LLM calls per question). A paid key removes the ceiling.
- Recommended: a HuggingFace token from <https://huggingface.co/settings/tokens> (avoids download throttling)

## 1. Clone and configure

```bash
git clone https://github.com/Saleep24/grad-assistant-honors
cd grad-assistant-honors
cp .env.example .env
```

Edit `.env`. Minimum for RAG mode:

```bash
LLM_MODEL=gemini/gemini-3.8-flash
GEMINI_API_KEY=AIza...
LLM_BASE_URL=
RETRIEVAL_MODE=rag
QDRANT_HOST=localhost
QDRANT_PORT=6333
HF_TOKEN=hf_xxxxxxxxxxxxxxxx       # optional but recommended
CANONICAL_SOURCE_URL=https://catalog.usm.edu/index.php?catoid=39
```

## 2. Install dependencies

```bash
uv sync
```

First sync downloads ~700 MB of Python packages — 5–10 min.

## 3. Start Qdrant

Pick one:

```bash
# (a) Docker — easiest if you don't want a system-level install
docker run -d --name qdrant \
  -p 6333:6333 \
  -v $(pwd)/data/qdrant_storage:/qdrant/storage \
  --restart unless-stopped \
  qdrant/qdrant

# (b) Native binary (no Docker) from https://github.com/qdrant/qdrant/releases
QDRANT__STORAGE__STORAGE_PATH=$(pwd)/data/qdrant_storage ./qdrant
# On macOS, scripts/start_demo.sh launches Qdrant and the web app with checks
```

## 4. Provide source data

Drop your bulletin PDF (or any other source PDF) under `data/`. Then ingest:

```bash
uv run python scripts/ingest_documents.py \
  --pdf "data/2025-2026 complete Graduate Bulletin.pdf" \
  --no-context
```

This chunks the PDF, embeds dense+sparse vectors locally, and upserts to Qdrant. Takes 3–10 min depending on CPU. Drop `--no-context` to also enrich each chunk with an LLM-generated context preamble (slower, ~500 LLM calls).

For a CS-only subset crawled from the catalog instead of the full bulletin:

```bash
uv run python scripts/extract_cs_catalog.py
# Produces data/cs_catalog.md — point CAG_SOURCE_PATH at it for CAG mode
```

## 5. Talk to it

Three ways:

```bash
# Web UI + chat API
uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
# Browse to http://localhost:8000

# Interactive CLI
uv run python scripts/chat.py

# Email auto-reply (after IMAP/SMTP creds are in .env)
uv run python scripts/email_autoreply.py
```

## 6. Read the docs (locally)

```bash
uv run mkdocs serve
# → http://127.0.0.1:8001 with auto-reload
```

Or once the API is running:

```
http://localhost:8000/docs
```

(MkDocs is already on dev deps — no extra install step.)

## What's next

- Architecture: [System Overview](architecture/overview.md)
- Read the conventions before writing code: [Developer Standards](developer/standards.md)
- Production deploy: [Operations → Deployment](operations/deployment.md)

## Common dev commands

| Task | Command |
|---|---|
| Run the API with auto-reload | `uv run uvicorn grad_assistant.api.app:create_app --factory --reload` |
| Lint | `uv run ruff check src scripts` |
| Format | `uv run ruff format src scripts` |
| Build the docs | `uv run mkdocs build` |
| Serve docs locally | `uv run mkdocs serve` |
| Open a Python REPL | `uv run python` |
| Run a script | `uv run python scripts/<name>.py` |
| Dump Qdrant collection size | `curl localhost:6333/collections/grad_assistant` |
| Wipe RAG corpus + re-ingest | `curl -X DELETE localhost:6333/collections/grad_assistant`, then re-run ingest |
| Wipe semantic cache | `curl -X DELETE localhost:6333/collections/grad_cache` |
