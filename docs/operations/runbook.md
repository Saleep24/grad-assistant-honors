# Runbook

Day-2 ops, troubleshooting, and the canonical configuration reference.

## Quick health checks

```bash
# All services up?
systemctl --user status grad-qdrant grad-api grad-email grad-runner

# API responsive?
curl http://localhost:8000/api/health

# Qdrant collections present?
curl http://localhost:6333/collections

# Cache collection ready?
curl -X POST http://localhost:8000/api/admin/ensure-cache
```

## Common issues

### Install / build

#### `lxml` fails to compile during `uv sync`
Python is too new (3.13+). Use Python 3.12 — pinned in `.python-version`.

#### `NoSuchFile: model.onnx` from fastembed
Partial download in `~/.cache/fastembed`. Delete and re-run:
```bash
rm -rf ~/.cache/fastembed
```

#### Download stuck at ~8 KB/s
HuggingFace is rate-limiting unauthenticated requests. Set `HF_TOKEN` in `.env` (free token from <https://huggingface.co/settings/tokens>).

### Runtime

#### LLM API returns 429
Rate limit. Both providers auto-retry with exponential backoff up to 4 attempts, honoring Retry-After. Reduce LLM-call volume by disabling `evaluate` / `validate` for RAG mode (in `agent/graph.py`).

#### System crashes / kicks back to login on heavy compute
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
Add `torch>=2.0` to `dependencies`, then `rm uv.lock && uv lock && uv sync --reinstall`.

### Email worker

#### Email worker reprocesses the same email forever
Failed handler runs no longer mark seen. Manually mark read in Gmail to break the loop, then check logs.

#### Drafts don't appear in Gmail Drafts folder
Gmail's IMAP drafts folder is `[Gmail]/Drafts`, not `Drafts`. The drafter auto-detects via the `\Drafts` IMAP special-use flag. Verify:
```bash
uv run python -c "from dotenv import load_dotenv; load_dotenv(); import imaplib, os; c=imaplib.IMAP4_SSL(os.environ['IMAP_HOST']); c.login(os.environ['IMAP_USER'], os.environ['IMAP_PASSWORD']); print(c.list())"
```

### Cache

#### Cache hits feel wrong / serving outdated answers
Either:
- A document was re-ingested but the cache wasn't evicted. Call `evict_by_chunk_ids` for the changed chunk IDs (or wipe the cache collection: `curl -X DELETE http://localhost:6333/collections/grad_cache`).
- The TTL is too long for the content class. Tune `CACHE_TTL_STABLE` / `CACHE_TTL_SEMI` down.
- The distance threshold is too loose. Tighten `CACHE_DISTANCE_THRESHOLD` (try 0.08).

#### Cache hit rate is low
Expected for first weeks — admissions traffic has long-tail uniqueness. Check logs for `cache_skipped` events to see *why* questions are bypassing:
```bash
journalctl --user -u grad-api -f | grep cache_
```
If most are `not_cacheable` from `ttl_class=volatile`, the keyword tables in `cache_policy.py` are too aggressive.

#### Disable the cache without redeploying
Set `CACHE_ENABLED=false` in `.env`, restart `grad-api`. The DI container hands back a no-op cache.

### CD / runner issues

#### Auto-deploy logs say "on 'X', not 'main' — skipping deploy"
The home server is checked out on a non-`main` branch. Auto-update refuses to run. Fix:
```bash
cd ~/projects/grad-assistant
git checkout main
git pull origin main
```
The next runner job will deploy normally.

#### GitHub runner unit fails with `203/EXEC: No such file or directory`
The runner was installed in a different path than the unit expects. Either move it to `~/projects/grad-assistant/actions-runner/` or edit the unit's `WorkingDirectory` and `ExecStart` to your actual path.

#### GitHub runner says "session already exists" / "Conflict"
Orphan runner processes from a previous interactive `./run.sh` are holding the session:
```bash
systemctl --user stop grad-runner
pkill -f Runner.Listener; pkill -f run-helper.sh; pkill -f run.sh
systemctl --user start grad-runner
```
The unit uses `KillMode=mixed` so future restarts clean up children automatically.

## Configuration reference

All settings load from `.env` via pydantic-settings. See `.env.example` for the canonical list.

### LLM
| Variable | Default | Notes |
|---|---|---|
| `LLM_MODEL` | `gemini/gemini-3.8-flash` | LiteLLM-compatible string. `meta/...` routes to MetaLlamaProvider. |
| `LLM_BASE_URL` | empty | Only for self-hosted endpoints such as Ollama |
| `GEMINI_API_KEY` | – | Required for `gemini/...` models |
| `LLAMA_API_KEY` | – | Required if `LLM_MODEL` starts with `meta/` |
| `ANTHROPIC_API_KEY` | – | LiteLLM Claude |
| `OPENAI_API_KEY` | – | LiteLLM GPT |

### Retrieval
| Variable | Default | Notes |
|---|---|---|
| `RETRIEVAL_MODE` | `rag` | `rag` or `cag` |
| `CAG_SOURCE_PATH` | `data/bulletin.pdf` | Used when `RETRIEVAL_MODE=cag` |
| `CANONICAL_SOURCE_URL` | – | Replaces `file://` URLs in citations |
| `QDRANT_HOST` | `localhost` | |
| `QDRANT_PORT` | `6333` | |
| `QDRANT_API_KEY` | – | Required for Qdrant Cloud |
| `QDRANT_COLLECTION` | `grad_assistant` | RAG corpus collection |
| `EMBEDDING_MODEL` | `nomic-ai/nomic-embed-text-v1.5` | fastembed |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | sentence-transformers |

### Semantic cache
| Variable | Default | Notes |
|---|---|---|
| `CACHE_ENABLED` | `true` | Set `false` to disable without redeploy |
| `CACHE_COLLECTION` | `grad_cache` | Separate Qdrant collection from corpus |
| `CACHE_DISTANCE_THRESHOLD` | `0.10` | Cosine distance, looser = more hits but more risk |
| `CACHE_MIN_CONFIDENCE_TO_WRITE` | `0.80` | Only write answers ≥ this confidence |
| `CACHE_MIN_QUERY_LENGTH` | `15` | Reject too-short queries (typos / fragments) |
| `CACHE_TTL_STABLE` | `604800` | 7 days — stable answers (program overview, etc.) |
| `CACHE_TTL_SEMI` | `86400` | 24 hours — per-term content (GRE, tuition) |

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

### Caches on disk
| Variable | Default | Notes |
|---|---|---|
| `HF_TOKEN` | – | Strongly recommended — avoids HF download throttling |
| `FASTEMBED_CACHE_DIR` | `~/.cache/fastembed` | Embedding models |
| `HF_HOME` | `~/.cache/huggingface` | Reranker model |

## API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness probe |
| POST | `/api/chat` | Send a question, get an answer |
| POST | `/api/admin/ensure-collection` | Idempotent — creates the RAG corpus collection |
| POST | `/api/admin/ensure-cache` | Idempotent — creates the cache collection |
| GET | `/api/swagger` | OpenAPI UI (FastAPI's built-in) |
| GET | `/docs/` | This documentation site |
| GET | `/` | Web UI |
