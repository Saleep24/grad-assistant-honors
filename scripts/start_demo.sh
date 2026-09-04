#!/usr/bin/env bash
# One-command demo startup: Qdrant + checks + web app in the foreground.
# Usage: ./scripts/start_demo.sh   (Ctrl+C stops the web app; Qdrant stays up)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

QDRANT_BIN="$HOME/.local/bin/qdrant"
QDRANT_URL="http://localhost:6333"
EXPECTED_POINTS=874

echo "==> [1/5] Checking Qdrant on port 6333..."
if curl -sf -m 2 "$QDRANT_URL/healthz" > /dev/null; then
    echo "    Already running."
else
    if [ ! -x "$QDRANT_BIN" ]; then
        echo "ERROR: Qdrant binary not found at $QDRANT_BIN" >&2
        exit 1
    fi
    echo "    Not running. Launching detached (log: _notes/qdrant.log)..."
    mkdir -p "$ROOT/_notes"
    QDRANT__STORAGE__STORAGE_PATH="$ROOT/data/qdrant_storage" \
        nohup "$QDRANT_BIN" > "$ROOT/_notes/qdrant.log" 2>&1 &
    disown
fi

echo "==> [2/5] Waiting for Qdrant to become healthy (up to 30s)..."
healthy=""
for _ in $(seq 1 30); do
    if curl -sf -m 2 "$QDRANT_URL/healthz" > /dev/null; then
        healthy=yes
        break
    fi
    sleep 1
done
if [ -z "$healthy" ]; then
    echo "ERROR: Qdrant did not become healthy within 30s." >&2
    echo "       Check _notes/qdrant.log for details." >&2
    exit 1
fi
echo "    Healthy."

echo "==> [3/5] Verifying the grad_assistant collection..."
points="$(curl -sf "$QDRANT_URL/collections/grad_assistant" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["points_count"])' \
    2>/dev/null || echo missing)"
if [ "$points" = "missing" ] || [ "$points" = "0" ]; then
    echo "" >&2
    echo "!!! STOP: collection grad_assistant is missing or empty (got: $points)." >&2
    echo "!!! Do NOT demo like this. Re-ingest first:" >&2
    echo "!!!   uv run python scripts/ingest_documents.py --pdf \"data/2025-2026 complete Graduate Bulletin.pdf\" --no-context" >&2
    exit 1
fi
if [ "$points" != "$EXPECTED_POINTS" ]; then
    echo "    WARNING: expected $EXPECTED_POINTS points, found $points. Continuing anyway."
else
    echo "    grad_assistant has $points points."
fi

echo "==> [4/5] Checking GEMINI_API_KEY in .env..."
if ! grep -q '^GEMINI_API_KEY=..*' .env 2>/dev/null; then
    echo "ERROR: GEMINI_API_KEY is missing or empty in .env. Add it, then rerun." >&2
    exit 1
fi
echo "    Set."

echo "==> [5/5] Starting the web app on port 8000..."
existing_pid="$(lsof -ti tcp:8000 -sTCP:LISTEN 2>/dev/null || true)"
if [ -n "$existing_pid" ]; then
    if curl -sf -m 2 http://localhost:8000/api/health > /dev/null; then
        echo "    The app is ALREADY running (pid $existing_pid)."
        echo ""
        echo "==> Open:  http://localhost:8000"
        exit 0
    fi
    echo "ERROR: port 8000 is taken by another process (pid $existing_pid)." >&2
    echo "       Stop it with:  kill $existing_pid   then rerun this script." >&2
    exit 1
fi

echo ""
echo "============================================================"
echo "  When you see 'Application startup complete' below, open:"
echo ""
echo "      http://localhost:8000"
echo ""
echo "  Leave this terminal open. Ctrl+C stops the web app."
echo "============================================================"
echo ""
exec uv run uvicorn grad_assistant.api.app:create_app --factory --port 8000
