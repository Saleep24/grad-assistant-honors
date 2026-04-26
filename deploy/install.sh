#!/usr/bin/env bash
# One-shot installer: downloads Qdrant binary, installs systemd user units,
# enables linger so services run even when you're logged out.
#
# Re-runnable safely. Run from anywhere:
#   bash deploy/install.sh

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
QDRANT_BIN="$HOME/.local/bin/qdrant"
QDRANT_VERSION="${QDRANT_VERSION:-latest}"

green() { printf "\033[0;32m%s\033[0m\n" "$*"; }
red()   { printf "\033[0;31m%s\033[0m\n" "$*" >&2; }

# 1. Verify .env exists
if [[ ! -f "$PROJECT_DIR/.env" ]]; then
    red ".env not found at $PROJECT_DIR/.env — copy .env.example first and fill it in"
    exit 1
fi

# 2. Verify the venv is built
if [[ ! -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    red ".venv missing — run 'uv sync' first in $PROJECT_DIR"
    exit 1
fi

# 3. Install qdrant binary if missing
if [[ ! -x "$QDRANT_BIN" ]]; then
    green "Installing qdrant binary to $QDRANT_BIN"
    mkdir -p "$HOME/.local/bin"
    tmp="$(mktemp -d)"
    if [[ "$QDRANT_VERSION" == "latest" ]]; then
        url="https://github.com/qdrant/qdrant/releases/latest/download/qdrant-x86_64-unknown-linux-gnu.tar.gz"
    else
        url="https://github.com/qdrant/qdrant/releases/download/${QDRANT_VERSION}/qdrant-x86_64-unknown-linux-gnu.tar.gz"
    fi
    curl -fL "$url" -o "$tmp/qdrant.tar.gz"
    tar xzf "$tmp/qdrant.tar.gz" -C "$tmp"
    install -m 0755 "$tmp/qdrant" "$QDRANT_BIN"
    rm -rf "$tmp"
    green "qdrant installed: $($QDRANT_BIN --version 2>&1 | head -1)"
else
    green "qdrant already installed: $($QDRANT_BIN --version 2>&1 | head -1)"
fi

# 4. Make sure ~/.local/bin is on PATH for current session feedback
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "  (note: add \$HOME/.local/bin to your PATH if not already)" ;;
esac

# 5. Install / refresh systemd user unit files
green "Installing systemd user units to $SYSTEMD_USER_DIR"
mkdir -p "$SYSTEMD_USER_DIR"
for unit in grad-qdrant.service grad-api.service grad-email.service; do
    cp "$PROJECT_DIR/deploy/systemd/$unit" "$SYSTEMD_USER_DIR/$unit"
    echo "  installed $unit"
done

# 6. Reload systemd, enable + start services
systemctl --user daemon-reload
systemctl --user enable --now grad-qdrant.service grad-api.service grad-email.service

# Note: grad-runner.service is not installed by default — it requires
# actions-runner to be configured first against your specific GitHub repo.
# After registering the runner with `./config.sh`, install with:
#   cp deploy/systemd/grad-runner.service ~/.config/systemd/user/
#   systemctl --user enable --now grad-runner.service

# 7. Enable linger so services survive logout (requires sudo, one-time)
if ! loginctl show-user "$USER" 2>/dev/null | grep -q '^Linger=yes'; then
    green "Enabling user linger (services run after logout) — needs sudo"
    sudo loginctl enable-linger "$USER"
else
    green "Linger already enabled"
fi

# 8. Status report
green "—— Status ——"
systemctl --user --no-pager status grad-qdrant.service grad-api.service grad-email.service | head -30

green ""
green "Done. UI: http://localhost:8000"
green "Logs: journalctl --user -u grad-api -f"
