# Continuous Deployment

> **Status: currently disabled.** The workflow is parked at `.github/workflows/deploy.yml.disabled` until a self-hosted runner on hardware we control is registered (issue #12). The description below is how it works when enabled.

Push to `main` → home server pulls and restarts services automatically. Latency from push to live: ~15–30 seconds.

Implemented via a **GitHub Actions self-hosted runner** running on the home server.

## Architecture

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
deploy/auto-update.sh  (git pull → uv sync if deps changed
                        → mkdocs build → systemctl restart)
   │
   ▼
smoke test /api/health
```

## One-time setup

1. **Register the runner with GitHub**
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

## Day-to-day

```bash
git push origin main

# Watch the deploy live (optional)
journalctl --user -u grad-runner -f

# Or in a browser
# https://github.com/<you>/grad-assistant/actions
```

## What `auto-update.sh` does

1. **Refuses to run** if the home-server checkout isn't on `$BRANCH` (default: `main`). Prevents accidentally pulling into a feature branch.
2. **Skips** if there are uncommitted local changes (won't trample WIP).
3. Fast-forwards to `origin/$BRANCH`.
4. Runs `uv sync --frozen` only if `pyproject.toml` or `uv.lock` changed.
5. Rebuilds the docs site (`mkdocs build`) so `/docs` reflects the new commit.
6. Restarts `grad-api` and `grad-email`. Qdrant stays up — code changes don't affect it.
7. Smoke-tests `/api/health` and fails the workflow if the API doesn't come back up.

## Manual deploy (without pushing)

```bash
# From your laptop
gh workflow run "Deploy to home server"

# Directly on the home server
~/projects/grad-assistant/deploy/auto-update.sh
```

## Disabling auto-deploy temporarily

```bash
systemctl --user stop grad-runner          # runner offline; pushes queue
# When ready:
systemctl --user start grad-runner         # processes any queued jobs
```

## Security note

The runner executes whatever's in `deploy.yml` with your user's permissions. On a private repo with you as the only committer, this is fine. If the repo opens to outside contributors, enable **Settings → Actions → General → "Require approval for all outside collaborators"**.

## Common failure modes

See [Runbook → CD / runner issues](runbook.md#cd-runner-issues).
