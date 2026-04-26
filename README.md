# Graduate Admissions AI Assistant

An AI chatbot that answers prospective graduate students' questions about USM admissions, programs, deadlines, and requirements — grounded in the official Graduate Bulletin. Designed to relieve graduate coordinators from repetitive email triage.

The system can reach students through three channels:
- **Web UI** (USM-themed chat page served by the API)
- **Interactive CLI** (terminal REPL for testing)
- **Email auto-reply** (IMAP poller that drafts or sends replies based on confidence)

## Quick Start

```bash
git clone <repo> grad-assistant && cd grad-assistant
cp .env.example .env && nano .env             # fill in LLAMA_API_KEY, etc.
uv sync                                        # install Python deps (~5-10 min first time)
docker run -d -p 6333:6333 -v $(pwd)/data/qdrant:/qdrant/storage qdrant/qdrant
uv run python scripts/ingest_documents.py --pdf data/bulletin.pdf --no-context
uv run python scripts/chat.py                  # talk to it in the terminal
```

That gets you a working bot. For a production setup with auto-restarting services, see [Deployment](#deployment).

## Architecture

```mermaid
flowchart TB
    subgraph Channels["Channels"]
        WebUI["Web UI (HTML/JS)"]
        CLI["Interactive CLI"]
        EmailLoop["Email Loop (poll)"]
    end

    subgraph Agent["LangGraph CRAG Agent"]
        direction LR
        Classify[classify] --> CacheChk[cache_lookup]
        Classify --> Retrieve[retrieve]
        CacheChk --> Retrieve
        Retrieve --> Eval[evaluate]
        Eval -->|sufficient| Gen[generate]
        Eval -->|insufficient| Retrieve
        Gen --> Valid[validate]
        Valid -->|faithful| OUT((response))
        Valid -->|unfaithful| Fall[fallback]
        Fall --> OUT
        CacheChk -->|hit| OUT
    end

    subgraph LLM["LLM (pluggable)"]
        Meta[Meta Llama API]
        Lite[LiteLLM → Claude/GPT/Ollama]
    end

    subgraph Retrieval["Retrieval (Retriever protocol)"]
        Hybrid[HybridRetriever<br/>dense+sparse+rerank]
        CAG[CAGRetriever<br/>full-doc context]
    end

    subgraph Storage["Storage"]
        Qdrant[(Qdrant<br/>dense + sparse vectors)]
    end

    Channels --> Agent
    Agent --> LLM
    Agent --> Retrieval
    Hybrid --> Qdrant
```

The agent is a 7-node LangGraph state machine implementing the **Corrective RAG** (CRAG) pattern. Two retrieval strategies (RAG via Qdrant, or CAG with the whole document in context) are interchangeable through the `Retriever` protocol — the agent code doesn't change between them.

For a deeper dive, see [PLAN_VS_IMPLEMENTATION.md](PLAN_VS_IMPLEMENTATION.md).

## Why CRAG (not plain RAG)

Basic RAG (embed → top-k → generate) fails on university content because:

- Student questions are often multi-part ("CS PhD GRE requirements *and* the international waiver?")
- University content is relational (deadlines depend on program, which depends on department)
- Hallucinations on deadlines or admission requirements are unacceptable

CRAG adds two safety layers:
1. **Retrieval evaluation** — agent asks the LLM "is this context sufficient?" before generating, retries with reformulated query if not
2. **Faithfulness validation** — every answer is checked against the source context; unfaithful answers trigger a stricter regeneration

## Retrieval Modes

Switch via `RETRIEVAL_MODE` in `.env`. No code changes required — both modes implement the same `Retriever` protocol.

### RAG mode (`RETRIEVAL_MODE=rag`)

Three-stage retrieval: dense (Nomic Embed) + sparse (BM42) hybrid search via Qdrant's RRF fusion → cross-encoder rerank → top-5 chunks. Required for large knowledge bases that don't fit in context.

```
question → embed (dense+sparse) → Qdrant hybrid → rerank → top-5 → LLM
```

### CAG mode (`RETRIEVAL_MODE=cag`)

Loads a single document once and serves it whole on every query. No Qdrant, no embedder. Use for bounded sources that fit in the LLM context window (Llama 4 Maverick = 128K tokens, ~500K chars).

```
question → full document as context → LLM
```

## The 7 Agent Nodes

Implemented in `src/grad_assistant/agent/nodes.py`, wired together in `agent/graph.py`.

| Node | Purpose | LLM call? |
|---|---|---|
| **classify** | Categorize as SIMPLE / MODERATE / COMPLEX for adaptive routing | yes |
| **cache_lookup** | Cosine-sim match against pre-computed Q/A pairs (skip retrieval on hit) | no |
| **retrieve** | Run the configured Retriever (CAG or Hybrid). Rewrites `file://` source URLs to `CANONICAL_SOURCE_URL` | no |
| **evaluate** | Check if retrieved context covers the question (CRAG corrective gate) | yes |
| **generate** | Compose the answer using a channel-aware system prompt (web vs email) | yes |
| **validate** | Verify the answer is grounded in context (faithfulness check) | yes |
| **fallback** | Re-generate with stricter "use only context" instructions if validation fails | yes |

Worst case: 5 LLM calls per question (classify + evaluate + generate + validate + fallback). Best case: 0 (cache hit).

## Tech Stack

| Layer | Choice | Notes |
|---|---|---|
| Orchestration | **LangGraph** | Stateful agent graph with cycles |
| LLM (default) | **Meta Llama 4 Maverick 17B** via `api.llama.com` | Direct httpx client (non-standard response format) |
| LLM (alt) | Claude / GPT / Ollama via **LiteLLM** | Swap with `LLM_MODEL` env var |
| Dense embeddings | **Nomic Embed Text v1.5** (768-dim) | CPU via fastembed/ONNX |
| Sparse embeddings | **Qdrant BM42** | Attention-based sparse, hybrid search |
| Reranker | **ms-marco-MiniLM-L-6-v2** | Cross-encoder, top-20 → top-5 |
| Vector DB | **Qdrant** | Native dense+sparse with RRF fusion |
| Web crawling | **Crawl4AI** (Playwright) | JS rendering, clean markdown |
| PDF parsing | **PyMuPDF** | Fast, reliable text extraction |
| API | **FastAPI + uvicorn** | Async, typed |
| Email | Python stdlib `imaplib` / `smtplib` | Auto-detects `[Gmail]/Drafts` |
| Config | **pydantic-settings** | All config from `.env` |
| Logging | **structlog** | Structured JSON logs |
| Package manager | **uv** | Fast, lockfile-based |

## Project Structure

```
grad-assistant/
├── pyproject.toml                   # uv-managed dependencies
├── docker-compose.yml               # Qdrant + app + email worker
├── Dockerfile                       # Multi-stage build for the app
├── .env.example                     # Configuration template
├── deploy/
│   ├── install.sh                   # systemd installer (native deploy)
│   ├── auto-update.sh               # pull-and-restart script (used by CI)
│   └── systemd/                     # Unit files for grad-{qdrant,api,email,runner}
├── .github/
│   └── workflows/
│       └── deploy.yml               # GitHub Actions self-hosted runner deploy
├── src/
│   └── grad_assistant/
│       ├── config.py                # pydantic-settings
│       ├── llm.py                   # LiteLLMProvider (Anthropic/OpenAI/Ollama)
│       ├── core/
│       │   ├── protocols.py         # LLMProvider, Retriever, Embedder, ...
│       │   ├── models.py            # Document, Chunk, RetrievalResult, UsageStats
│       │   └── exceptions.py
│       ├── providers/
│       │   └── meta_llama.py        # Direct httpx client for api.llama.com
│       ├── crawl/
│       │   ├── crawler.py           # Crawl4AI wrapper
│       │   ├── pdf_extractor.py     # PyMuPDF
│       │   └── cleaning.py          # Markdown cleaning
│       ├── ingest/
│       │   ├── chunker.py           # Section-aware semantic chunking
│       │   ├── contextualizer.py    # LLM chunk-context preamble (optional)
│       │   ├── embedder.py          # FastEmbed dense + sparse
│       │   └── store.py             # Qdrant upsert (dense + sparse, hybrid)
│       ├── retrieval/
│       │   ├── hybrid.py            # 3-stage retrieval pipeline
│       │   ├── reranker.py          # Cross-encoder reranker
│       │   ├── cag.py               # CAGRetriever (full-doc context)
│       │   └── cache.py             # ResponseCache (cosine sim Q/A pairs)
│       ├── agent/
│       │   ├── graph.py             # LangGraph state machine
│       │   ├── nodes.py             # 7 nodes (classify, retrieve, ...)
│       │   └── prompts.py           # Web + email channel-specific prompts
│       ├── email/
│       │   ├── inbox.py             # IMAP unseen-email reader
│       │   ├── drafter.py           # Save reply to Drafts folder
│       │   └── sender.py            # SMTP send (when confidence ≥ threshold)
│       └── api/
│           ├── app.py               # FastAPI factory
│           ├── routes.py            # /api/chat, /api/health
│           ├── middleware.py        # logging, CORS
│           ├── dependencies.py      # DI container (lru_cache factories)
│           └── static/
│               └── index.html       # USM-themed web UI
└── scripts/
    ├── chat.py                      # Interactive CLI (Rich)
    ├── crawl_university.py          # Crawl an entire university site
    ├── extract_cs_catalog.py        # Targeted CS-only catalog extractor
    ├── ingest_documents.py          # Chunk + embed + store (PDF or JSON)
    ├── email_autoreply.py           # Email poll loop
    └── run_evaluation.py            # RAGAS metrics
```

## Developer Guide

### Prerequisites

- **Python 3.11 or 3.12** (avoid 3.13+ — `lxml` may fail to compile)
- **uv** ([install](https://docs.astral.sh/uv/getting-started/installation/))
- **Docker** OR a native Qdrant binary
- A Llama API key from <https://api.llama.com> (free tier works)
- Optionally: a HuggingFace token from <https://huggingface.co/settings/tokens> (avoids download throttling)

### 1. Clone and configure

```bash
git clone https://github.com/aashish-thapa/grad-assistant
cd grad-assistant
cp .env.example .env
```

Edit `.env`. Minimum required for RAG mode:

```bash
LLM_MODEL=meta/Llama-4-Maverick-17B-128E-Instruct-FP8
LLAMA_API_KEY=LLM|...
LLM_BASE_URL=
RETRIEVAL_MODE=rag
QDRANT_HOST=localhost
QDRANT_PORT=6333
HF_TOKEN=hf_xxxxxxxxxxxxxxxx     # optional but recommended
CANONICAL_SOURCE_URL=https://catalog.usm.edu/index.php?catoid=39
```

### 2. Install dependencies

```bash
uv sync
```

First sync downloads ~700MB of Python packages and takes 5-10 min.

### 3. Start Qdrant

Pick one:

```bash
# (a) Docker — easiest if you don't want a system-level install
docker run -d --name qdrant \
  -p 6333:6333 \
  -v $(pwd)/data/qdrant_storage:/qdrant/storage \
  --restart unless-stopped \
  qdrant/qdrant

# (b) Native binary (Arch Linux example)
yay -S qdrant
qdrant   # runs in foreground; use systemd for background
```

### 4. Provide the source data

Drop your bulletin PDF (or any other source PDF) under `data/`. Then ingest:

```bash
uv run python scripts/ingest_documents.py \
  --pdf "data/2025-2026 complete Graduate Bulletin.pdf" \
  --no-context
```

This chunks the PDF, embeds dense+sparse vectors locally, and upserts to Qdrant. Takes 3-10 minutes depending on CPU. Drop `--no-context` to also enrich each chunk with an LLM-generated context preamble (slower, ~500 LLM calls).

For a CS-only subset crawled from the catalog instead of the full bulletin:

```bash
uv run python scripts/extract_cs_catalog.py
# Produces data/cs_catalog.md — point CAG_SOURCE_PATH at it
```

### 5. Run any of the three channels

```bash
# Web UI + chat API
uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
# Browse to http://localhost:8000

# CLI
uv run python scripts/chat.py

# Email auto-reply (after IMAP/SMTP creds are in .env)
uv run python scripts/email_autoreply.py
```

### Common dev tasks

| Task | Command |
|---|---|
| Run the API with auto-reload | `uv run uvicorn grad_assistant.api.app:create_app --factory --reload` |
| Lint | `uv run ruff check src scripts` |
| Format | `uv run ruff format src scripts` |
| Type-check | `uv run mypy src` (mypy not installed by default — `uv add --dev mypy` first) |
| Open a Python REPL with deps loaded | `uv run python` |
| Run any script | `uv run python scripts/<name>.py` |
| Dump current Qdrant collection size | `curl localhost:6333/collections/grad_assistant` |
| Wipe vectors and start fresh | `curl -X DELETE localhost:6333/collections/grad_assistant` then re-ingest |

### Adding a new LLM provider

1. Implement the `LLMProvider` protocol in `src/grad_assistant/providers/<name>.py`
2. Add a routing case in `api/dependencies.py::get_llm()`
3. Add the model prefix to `.env.example`

The protocol is just `async generate(prompt, system) -> str`. No inheritance, no framework coupling.

### Adding a new retrieval source

Implement `Retriever` (single method `async retrieve(query) -> list[RetrievalResult]`) in `src/grad_assistant/retrieval/<name>.py`. Wire it in `dependencies.py::get_retriever()`. The agent code never changes.

## Configuration Reference

All settings load from `.env` via pydantic-settings. See `.env.example` for the canonical list.

### LLM
| Variable | Default | Notes |
|---|---|---|
| `LLM_MODEL` | `ollama/llama3.1:8b` | LiteLLM-compatible model string. Use `meta/...` for Meta Llama API. |
| `LLM_BASE_URL` | `http://localhost:11434` | Ollama URL. Set empty for cloud APIs. |
| `LLAMA_API_KEY` | – | Required if `LLM_MODEL` starts with `meta/` |
| `ANTHROPIC_API_KEY` | – | For LiteLLM Claude |
| `OPENAI_API_KEY` | – | For LiteLLM GPT |

### Retrieval
| Variable | Default | Notes |
|---|---|---|
| `RETRIEVAL_MODE` | `rag` | `rag` or `cag` |
| `CAG_SOURCE_PATH` | `data/bulletin.pdf` | Used when `RETRIEVAL_MODE=cag` |
| `CANONICAL_SOURCE_URL` | – | Replaces `file://` URLs in citations |
| `QDRANT_HOST` | `localhost` | |
| `QDRANT_PORT` | `6333` | |
| `QDRANT_API_KEY` | – | Required for Qdrant Cloud |
| `QDRANT_COLLECTION` | `grad_assistant` | |
| `EMBEDDING_MODEL` | `nomic-ai/nomic-embed-text-v1.5` | fastembed model name |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | sentence-transformers model |

### Email
| Variable | Default | Notes |
|---|---|---|
| `IMAP_HOST` | – | e.g. `imap.gmail.com` |
| `IMAP_USER` | – | Mailbox address |
| `IMAP_PASSWORD` | – | App password (not account password) |
| `SMTP_HOST` | – | Required for auto-send |
| `SMTP_PORT` | `587` | STARTTLS |
| `SMTP_BCC` | – | Optional audit copy |
| `SEND_THRESHOLD` | `0.80` | Confidence ≥ this auto-sends; below saves draft |
| `POLL_INTERVAL` | `30` | seconds |
| `LOOKBACK_HOURS` | `24` | Only process emails from this window |
| `DO_NOT_REPLY` | `noreply,mailer-daemon,postmaster` | Substrings to skip |
| `REPLY_SIGNATURE` | `Best regards,\n<IMAP_USER>` | Appended after answer body |

### Caching
| Variable | Default | Notes |
|---|---|---|
| `HF_TOKEN` | – | Strongly recommended — avoids HF download throttling |
| `FASTEMBED_CACHE_DIR` | `~/.cache/fastembed` | Where embedding models live |
| `HF_HOME` | `~/.cache/huggingface` | Where reranker model lives |

## Deployment

Three options, ranked by setup pain.

### Option A — systemd user services (recommended for home server)

Best for a dedicated machine you want running 24/7. Survives reboots and logout via linger.

```bash
bash deploy/install.sh
```

The installer:
1. Downloads the Qdrant binary to `~/.local/bin/qdrant`
2. Copies three unit files to `~/.config/systemd/user/`
3. Reloads, enables, and starts: `grad-qdrant`, `grad-api`, `grad-email`
4. Runs `loginctl enable-linger` so services survive logout

**Day-2 commands:**

```bash
# Status
systemctl --user status grad-qdrant grad-api grad-email

# Logs (one or all)
journalctl --user -u grad-api -f
journalctl --user -u grad-qdrant -u grad-api -u grad-email -f

# Restart after editing prompts/code (also pull dependencies if needed)
git pull && uv sync && systemctl --user restart grad-api grad-email

# Stop everything
systemctl --user stop grad-qdrant grad-api grad-email

# Wipe vectors + start fresh
systemctl --user stop grad-qdrant
rm -rf data/qdrant_storage
systemctl --user start grad-qdrant
# then re-ingest
```

### Option B — Docker Compose

Single command brings up Qdrant + app + email worker.

```bash
docker compose up -d
docker compose logs -f                  # tail all services
docker compose exec app python scripts/ingest_documents.py --pdf data/bulletin.pdf --no-context
```

The compose file uses persistent volumes for Qdrant data and the model cache, so restarts don't redownload.

First build is slow (~30 min) because all Python deps are installed in the image. Subsequent builds use Docker layer cache and finish in seconds.

### Option C — Cloud (Fly.io / GCP / AWS)

For public access without owning hardware:

- **Fly.io**: smallest setup, ~$2/mo after free credit. See `fly.toml` for the multi-process config.
- **GCP $300 credit**: e2-medium VM running Docker Compose for ~12 free months.
- **AWS t3.micro**: free for 12 months but 1GB RAM is tight; needs swap.
- **Cloud Run + Qdrant Cloud**: truly free forever but requires dropping local fastembed/reranker for API equivalents.

Most production deployments will be **Option A on a USM-managed VM** with Caddy/Nginx in front for TLS.

### Making it reachable from outside (optional)

To share the bot with someone outside your local network, pick a tunnel with a stable URL:

```bash
# Tailscale Funnel — free forever, stable URL like https://<host>.<tailnet>.ts.net
sudo pacman -S tailscale && sudo systemctl enable --now tailscaled
sudo tailscale up
sudo tailscale funnel --bg 8000
# (one-time: enable Funnel for your tailnet at the URL the CLI prints)

# ngrok with free static domain (claim one at dashboard.ngrok.com)
ngrok http --domain=<your-name>.ngrok-free.app 8000

# Cloudflare named tunnel (needs a domain; ~$1/yr for .xyz)
cloudflared tunnel create grad-assistant
cloudflared tunnel route dns grad-assistant bot.yourdomain.com
cloudflared tunnel run grad-assistant
```

Avoid `cloudflared tunnel --url` (the trycloudflare.com quick tunnel) — its URL rotates on every restart, which breaks any link you've shared.

## Continuous Deployment

Push to `main` → home server pulls and restarts services automatically, via a **GitHub Actions self-hosted runner**.

### Architecture

```
git push main           ┌─── GitHub Actions API ───┐
   │                    │                          │
   ▼                    │   workflow queued        │
GitHub                  │                          │
   │                    │   pulls job →            │
   ▼                    ▼                          │
[runner on home]  ──── runs deploy.yml ────────────┘
   │
   ▼
deploy/auto-update.sh  (git pull → uv sync if deps changed → systemctl restart)
   │
   ▼
smoke test /api/health
```

Latency from push to live: ~15–30 seconds.

### One-time setup

1. **Register the runner** with GitHub
   - Repo → **Settings → Actions → Runners → New self-hosted runner** → Linux / x64
   - Run GitHub's install commands inside `~/projects/grad-assistant/actions-runner/` (the `actions-runner/` folder is gitignored)
   - When `./config.sh` prompts, press Enter for all defaults

2. **Install the runner systemd unit**
   ```bash
   cp deploy/systemd/grad-runner.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now grad-runner
   ```

3. **Verify**
   - `journalctl --user -u grad-runner -n 10` should show `Listening for Jobs`
   - GitHub repo → Settings → Actions → Runners shows the runner as **Idle** with a green dot

### Day-to-day workflow

```bash
# Just push
git push origin main

# Watch the deploy live (optional)
journalctl --user -u grad-runner -f

# Or in browser:
# https://github.com/<you>/grad-assistant/actions
```

The workflow (`.github/workflows/deploy.yml`) runs `deploy/auto-update.sh`, which:
- Skips if there are uncommitted local changes (won't trample WIP)
- Fast-forwards to `origin/main`
- Runs `uv sync --frozen` only if `pyproject.toml` or `uv.lock` changed
- Restarts `grad-api` and `grad-email` (Qdrant stays up — code changes don't affect it)
- Smoke-tests `/api/health` and fails the workflow if the API doesn't come back up

### Manual deploy (without pushing)

```bash
# Locally, from the workflow file's "workflow_dispatch" trigger:
gh workflow run "Deploy to home server"

# Or directly on the home server:
~/projects/grad-assistant/deploy/auto-update.sh
```

### Disabling auto-deploy temporarily

```bash
systemctl --user stop grad-runner          # runner sits offline; pushes queue
# When ready:
systemctl --user start grad-runner         # processes any queued jobs
```

### Security note

The runner executes whatever's in `deploy.yml` with your user's permissions. On a private repo with you as the only committer, this is fine. If you ever open the repo to outside contributors, enable **Settings → Actions → General → "Require approval for all outside collaborators"**.

## Web UI

Served at `/` by the FastAPI app. Single-page chat with USM black + gold theme, suggestion chips, markdown rendering, source citations, and per-message token usage.

The chat panel (`<div class="chat">` in `src/grad_assistant/api/static/index.html`) is self-contained and can be iframe'd or lifted into any USM page template.

## Email Integration

`scripts/email_autoreply.py` polls a coordinator inbox every `POLL_INTERVAL` seconds. For each unseen email:

```
read email → run agent (channel="email") → confidence?
                                              │
                       ┌──────────────────────┼─────────────┐
                       │                      │             │
                  ≥ SEND_THRESHOLD     < SEND_THRESHOLD     skip (blocklist)
                       │                      │             │
                       ▼                      ▼             ▼
                  SMTP send             Save to Drafts   leave seen
```

### Setup (Gmail)

1. Enable 2-Step Verification on the mailbox
2. Create an app password at <https://myaccount.google.com/apppasswords>
3. Set in `.env`:

   ```bash
   IMAP_HOST=imap.gmail.com
   IMAP_USER=gradbot@usm.edu
   IMAP_PASSWORD=<16-char app password>
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SEND_THRESHOLD=0.80
   ```

### Other providers

| Provider | IMAP host | SMTP host |
|---|---|---|
| Gmail / Workspace | `imap.gmail.com` | `smtp.gmail.com` |
| Outlook / Office365 | `outlook.office365.com` | `smtp.office365.com` |
| Zoho | `imap.zoho.com` | `smtp.zoho.com` |

### Safety gates (always active)

- Confidence threshold splits send vs draft
- `DO_NOT_REPLY` blocklist skips bounce/no-reply senders
- Failed messages are marked seen so they don't loop
- Reply threading via `In-Reply-To` / `References` headers preserved
- Optional `SMTP_BCC` audit copy of every sent reply

## Troubleshooting

### `lxml` fails to compile during `uv sync`
Your Python is too new (3.13+). Use Python 3.12 — the project pins this in `.python-version`.

### `NoSuchFile: model.onnx` from fastembed
Partial download in `~/.cache/fastembed`. Delete and re-run:
```bash
rm -rf ~/.cache/fastembed
```

### Download stuck at ~8 KB/s
HuggingFace is rate-limiting unauthenticated requests. Set `HF_TOKEN` in `.env` (free token from <https://huggingface.co/settings/tokens>).

### Meta Llama API returns 429 Too Many Requests
Rate limit. The provider auto-retries with exponential backoff up to 4 attempts. To reduce volume, drop the validate/evaluate nodes for RAG mode (in `agent/graph.py`).

### System crashes / kicks back to login on heavy compute
Likely AMD GPU + bundled NVIDIA torch libs probing the wrong driver. Pin torch to CPU build:
```toml
# pyproject.toml
[[tool.uv.index]]
name = "pytorch-cpu"
url = "https://download.pytorch.org/whl/cpu"
explicit = true
[tool.uv.sources]
torch = { index = "pytorch-cpu" }
```
Add `torch>=2.0` to `dependencies` so the source override applies, then `rm uv.lock && uv lock && uv sync --reinstall`.

### Email worker reprocesses the same email forever
Failed handler runs no longer mark seen. Manually mark read in Gmail to break the loop, then check logs for the actual error.

### GitHub runner says "session already exists" / "Conflict"
Orphan runner processes from a previous interactive `./run.sh` are holding the session. Kill them and restart the service:
```bash
systemctl --user stop grad-runner
pkill -f Runner.Listener; pkill -f run-helper.sh; pkill -f run.sh
systemctl --user start grad-runner
```
The unit uses `KillMode=mixed` so future restarts clean up children automatically.

### Auto-deploy logs say "on 'X', not 'main' — skipping deploy"
The home server is checked out on a branch other than `main` (the deploy branch). Auto-update refuses to run to avoid polluting the wrong branch. Fix:
```bash
cd ~/projects/grad-assistant
git checkout main
git pull origin main
```
The next runner job will deploy normally.

### GitHub runner unit fails with `203/EXEC: No such file or directory`
The runner was installed in a different path than the unit expects. Either move it to `~/projects/grad-assistant/actions-runner/` (where `grad-runner.service` looks) or edit the unit's `WorkingDirectory` and `ExecStart` to your actual path.

### Drafts don't appear in Gmail Drafts folder
Gmail's IMAP drafts folder is `[Gmail]/Drafts`, not `Drafts`. The drafter auto-detects via the `\Drafts` IMAP special-use flag — verify with:
```bash
uv run python -c "from dotenv import load_dotenv; load_dotenv(); import imaplib, os; c=imaplib.IMAP4_SSL(os.environ['IMAP_HOST']); c.login(os.environ['IMAP_USER'], os.environ['IMAP_PASSWORD']); print(c.list())"
```

## License

TBD
