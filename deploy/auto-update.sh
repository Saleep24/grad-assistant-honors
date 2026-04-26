#!/usr/bin/env bash
# Pull latest from origin/main. If anything changed, sync deps and restart
# the grad-api + grad-email services. No-op when already up to date.
#
# Designed to be called by the grad-autoupdate.timer systemd unit.

set -euo pipefail

PROJECT_DIR="${PROJECT_DIR:-$HOME/projects/grad-assistant}"
BRANCH="${DEPLOY_BRANCH:-main}"

cd "$PROJECT_DIR"

# Skip if there are uncommitted local changes (don't trample WIP)
if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "[autoupdate] uncommitted changes present, skipping pull"
    exit 0
fi

# Fetch only — don't merge yet, so we can detect "anything new?"
git fetch origin "$BRANCH" --quiet

local_sha=$(git rev-parse HEAD)
remote_sha=$(git rev-parse "origin/$BRANCH")

if [[ "$local_sha" == "$remote_sha" ]]; then
    echo "[autoupdate] up to date ($local_sha)"
    exit 0
fi

echo "[autoupdate] new commits detected"
echo "[autoupdate] local : $local_sha"
echo "[autoupdate] remote: $remote_sha"

# Detect what changed so we know whether to also re-sync deps
changed_files=$(git diff --name-only "$local_sha" "$remote_sha")
deps_changed=false
if echo "$changed_files" | grep -qE '^(pyproject\.toml|uv\.lock)$'; then
    deps_changed=true
fi

# Fast-forward only — never merge sideways into a dirty state
git merge --ff-only "origin/$BRANCH"
echo "[autoupdate] pulled $(git rev-parse --short HEAD)"

if [[ "$deps_changed" == "true" ]]; then
    echo "[autoupdate] dependency files changed → uv sync"
    uv sync --frozen
fi

# Restart application services. Qdrant doesn't need restart for code changes.
echo "[autoupdate] restarting services"
systemctl --user restart grad-api.service grad-email.service

echo "[autoupdate] done"
