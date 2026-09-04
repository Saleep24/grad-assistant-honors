# Graduate Admissions AI Assistant

An AI assistant that answers prospective graduate students' questions about admissions, programs, and requirements at The University of Southern Mississippi. Answers are grounded in the Graduate Bulletin and official program pages, and every reply includes a source link so the reader can verify it.

Built to relieve graduate coordinators from answering the same questions by email all year.

## How it works

A Corrective-RAG agent built with LangGraph. The bulletin and program pages are split into small passages and indexed in a local vector database. For each question the agent:

1. Classifies the question and checks a semantic answer cache
2. Retrieves the closest passages using dense and sparse search, reranked by a cross-encoder, with a boost for the program named in the question
3. Generates an answer from those passages only (Gemini 3.8 Flash by default)
4. Validates the answer claim by claim against the retrieved text; unfaithful answers are regenerated under stricter instructions or replaced with an honest referral
5. Returns the answer with a source link and confidence score, and caches validated answers (never time-sensitive ones like deadlines or tuition)

## Requirements

- Python 3.11 or 3.12 (3.13 breaks a dependency build)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Qdrant, either the native binary or Docker
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). The free tier works but is rate limited; the agent makes about 5 LLM calls per question.
- macOS or Linux. About 3 GB of disk for dependencies and models.

## Environment setup

```bash
git clone https://github.com/Saleep24/grad-assistant-honors
cd grad-assistant-honors
cp .env.example .env
```

Open `.env` and set at minimum:

```bash
GEMINI_API_KEY=your-key-here
LLM_MODEL=gemini/gemini-3.8-flash
RETRIEVAL_MODE=rag
```

Every other option is documented inline in [.env.example](.env.example). Then install dependencies (5 to 10 minutes the first time):

```bash
uv sync
```

## Start Qdrant and load the data

Start Qdrant, either way:

```bash
# Docker
docker run -d -p 6333:6333 -v $(pwd)/data/qdrant_storage:/qdrant/storage qdrant/qdrant

# Native binary, from https://github.com/qdrant/qdrant/releases
QDRANT__STORAGE__STORAGE_PATH=$(pwd)/data/qdrant_storage ./qdrant
```

Ingest the bulletin PDF (3 to 10 minutes; embedding models download on first run):

```bash
uv run python scripts/ingest_documents.py --pdf "data/2025-2026 complete Graduate Bulletin.pdf" --no-context
```

Optionally add live program pages on top:

```bash
uv run python scripts/ingest_web_pages.py \
  "https://www.usm.edu/graduate-programs/computer-science.php" \
  "https://www.usm.edu/graduate-programs/computer-science-phd.php"
```

## Run it

```bash
uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
```

Open http://localhost:8000 and ask a question. The chat supports follow-up questions and has a light and dark mode.

Once everything is set up, `./scripts/start_demo.sh` is the one-command start: it launches Qdrant if needed, verifies the indexed data and API key, and starts the web app, failing loudly if anything is wrong.

Other channels:

| Channel | Command |
|---|---|
| Terminal CLI | `uv run python scripts/chat.py` |
| Email auto-reply | `uv run python scripts/email_autoreply.py` |

The email channel is draft-only by default. Nothing is ever sent unless `EMAIL_MODE=send` is set explicitly, and even then only answers above the `SEND_THRESHOLD` confidence go out.

## Updating the source data

The corpus is a snapshot; it does not update itself. To refresh it:

1. Download the new bulletin PDF into `data/`
2. Re-run `scripts/ingest_documents.py` with the new file
3. Clear the answer cache so nothing grounded in the old text survives: `curl -X DELETE localhost:6333/collections/grad_cache`

Individual web pages can be refreshed any time with `scripts/ingest_web_pages.py`.

## Tests and evaluation

```bash
uv run pytest tests/ -q        # 48 tests, about 25 seconds, no network needed
uv run ruff check src/ scripts/ tests/
```

Both run automatically on every pull request. The end-to-end evaluation uses the committed 25-question set at [data/eval/test_set.json](data/eval/test_set.json), which covers factual, multi-hop, time-sensitive, out-of-scope, international, and cross-program questions:

```bash
uv run python scripts/run_evaluation.py
```

This makes real LLM calls, roughly 5 per question.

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
tests/                # unit tests plus a Node harness for the web UI
data/eval/            # committed evaluation question set
docs/                 # MkDocs documentation site
deploy/               # systemd units and install scripts (currently inactive)
data/                 # bulletin sources and Qdrant storage (not committed)
```

## Contributing

Read the [developer standards](docs/developer/standards.md) before opening a PR. Branch from `main`, keep commits small and conventional, and never commit `.env`. CI runs lint and tests on every pull request.

## About

Built as an honors research project (CSC 492H) at The University of Southern Mississippi. Not an official university service. License to be determined.
