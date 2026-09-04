# Deployment

Three options, ranked by setup pain. The reference deployment is **Option A — systemd user services on a home server**.

## Option A — systemd user services (recommended)

Best for a dedicated machine you want running 24/7. Survives reboots and logout via linger.

```bash
bash deploy/install.sh
```

The installer:

1. Downloads the Qdrant binary to `~/.local/bin/qdrant`
2. Copies three unit files to `~/.config/systemd/user/`
3. Reloads, enables, and starts: `grad-qdrant`, `grad-api`, `grad-email`
4. Runs `loginctl enable-linger` so services survive logout

A fourth unit, `grad-runner.service`, is **not** installed by default — it requires the GitHub Actions runner to be configured first. See [Continuous Deployment](continuous-deployment.md).

### Day-2 commands

```bash
# Status
systemctl --user status grad-qdrant grad-api grad-email

# Logs (one or all)
journalctl --user -u grad-api -f
journalctl --user -u grad-qdrant -u grad-api -u grad-email -f

# Restart after editing prompts/code
git pull && uv sync && systemctl --user restart grad-api grad-email

# Stop everything
systemctl --user stop grad-qdrant grad-api grad-email

# Wipe vectors and start fresh
systemctl --user stop grad-qdrant
rm -rf data/qdrant_storage
systemctl --user start grad-qdrant
# then re-ingest
```

## Option B — Docker Compose

Single command brings up Qdrant + app + email worker.

```bash
docker compose up -d
docker compose logs -f
docker compose exec app python scripts/ingest_documents.py --pdf data/bulletin.pdf --no-context
```

Persistent volumes for Qdrant data and the model cache. First image build is slow (~30 min); subsequent builds use Docker layer cache.

## Option C — Cloud (Fly.io / GCP / AWS)

For public access without owning hardware:

| Provider | Notes |
|---|---|
| **Fly.io** | Smallest setup, ~$2/mo after free credit. `fly.toml` defines the multi-process config. |
| **GCP $300 credit** | e2-medium VM running Docker Compose, ~12 free months. |
| **AWS t3.micro** | Free for 12 months but 1 GB RAM is tight; needs swap. |
| **Cloud Run + Qdrant Cloud** | Free forever, but requires dropping local fastembed/reranker for API equivalents. |

A USM-managed VM running Option A behind Caddy/Nginx is the most realistic production path.

## Public access from a home server

Pick a tunnel with a stable URL. We use **Tailscale Funnel** — free forever, predictable URL.

```bash
# Tailscale Funnel
sudo pacman -S tailscale && sudo systemctl enable --now tailscaled
sudo tailscale up
sudo tailscale funnel --bg 8000
# (one-time: enable Funnel for your tailnet at the URL the CLI prints)

# Alternatively, ngrok with a free static domain:
ngrok http --domain=<your-name>.ngrok-free.app 8000

# Or a Cloudflare named tunnel (needs a domain):
cloudflared tunnel create grad-assistant
cloudflared tunnel route dns grad-assistant bot.yourdomain.com
cloudflared tunnel run grad-assistant
```

**Avoid `cloudflared tunnel --url`** (the trycloudflare.com quick tunnel) — its URL rotates on every restart, which breaks any link you've shared.

## Build the docs site as part of deploy

The `mkdocs build` step runs in `deploy/auto-update.sh`. The built `site/` is gitignored — every deploy rebuilds it from `docs/`. No manual step required.

If you're running locally without `auto-update.sh`:

```bash
uv sync             # ensures mkdocs-material is installed
uv run mkdocs build
```

…then visit `http://localhost:8000/docs` once the API is up.

## Production checklist

- [ ] `.env` filled in (`GEMINI_API_KEY` at minimum)
- [ ] Bulletin PDF in `data/`
- [ ] `bash deploy/install.sh` succeeded
- [ ] `systemctl --user status grad-{qdrant,api,email}` shows all `active (running)`
- [ ] `curl http://localhost:8000/api/health` returns `{"status":"ok"}`
- [ ] Documents ingested (`POST /api/admin/ensure-collection` if creating fresh)
- [ ] Cache collection ready (`POST /api/admin/ensure-cache` — also runs at startup)
- [ ] Public URL set up via tunnel (if external access needed)
- [ ] GitHub Actions runner configured for CD ([next page](continuous-deployment.md))
