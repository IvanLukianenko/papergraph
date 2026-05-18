# Deployment

PaperGraph runs as four containers on a single VPS, orchestrated with
`docker compose`:

| Service        | Image                                | Purpose                                       |
| -------------- | ------------------------------------ | --------------------------------------------- |
| `caddy`        | `caddy:2.8-alpine`                   | Reverse proxy, automatic HTTPS, static server |
| `frontend-init`| `ghcr.io/<owner>/papergraph-frontend`| Copies built `dist/` into a shared volume     |
| `backend`      | `ghcr.io/<owner>/papergraph-backend` | FastAPI app on `:8000`                        |
| `db`           | `postgres:16-alpine`                 | Application database                          |

Caddy serves `https://${DOMAIN}/` from the static frontend volume and proxies
`/api/*` to the backend. TLS certs are issued by Let's Encrypt automatically.

Source of truth for the stack lives in [`infra/`](infra/). The deploy
workflow described below is **not** shipped with this repo (each operator's
host/domain/secrets differ) — this document is a reference you adapt and
drop into `.github/workflows/deploy.yml` in your own fork.

## One-time VPS bootstrap

On a fresh Ubuntu/Debian VPS:

```bash
# Install Docker engine + compose plugin
curl -fsSL https://get.docker.com | sh

# Create the deploy user and the install dir
sudo adduser --disabled-password --gecos '' deploy
sudo usermod -aG docker deploy
sudo mkdir -p /opt/papergraph
sudo chown deploy:deploy /opt/papergraph

# Add your CI public key to the deploy user
sudo -u deploy mkdir -p /home/deploy/.ssh
sudo -u deploy tee -a /home/deploy/.ssh/authorized_keys < ci_public_key.pub
sudo -u deploy chmod 600 /home/deploy/.ssh/authorized_keys

# Open ports 80/443 (configure your provider's firewall as well)
sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
```

Point your domain's `A` record at the VPS IP **before** the first deploy so
Let's Encrypt's HTTP-01 challenge can succeed.

## GitHub Secrets

Set these in **Settings → Secrets and variables → Actions** (and create an
`Environment: production` so the deploy step is gated):

| Secret              | Example                                                   |
| ------------------- | --------------------------------------------------------- |
| `VPS_HOST`          | `203.0.113.42`                                            |
| `VPS_USER`          | `deploy`                                                  |
| `VPS_SSH_KEY`       | private key matching `authorized_keys` on the VPS         |
| `DOMAIN`            | `papergraph.example.com`                                  |
| `ACME_EMAIL`        | `you@example.com` (Let's Encrypt notifications)           |
| `JWT_SECRET`        | 64+ random chars, e.g. `openssl rand -hex 48`             |
| `POSTGRES_PASSWORD` | strong random password                                    |

GHCR auth uses the workflow's built-in `GITHUB_TOKEN` — no PAT needed.

## Deploy flow

Once you've added a `.github/workflows/deploy.yml` along the lines below, it
should run on every push to `main`:

1. Build backend & frontend images, push to GHCR (tagged `latest` and a
   timestamped `YYYYMMDD-HHMMSS-<sha>` tag for rollback).
2. SSH to the VPS, copy `infra/docker-compose.yml` and `infra/Caddyfile` to
   `/opt/papergraph/`, render `.env` from secrets.
3. `docker login` to GHCR, `docker compose pull && up -d`.

Trigger manually any time with **Run workflow** on the Actions tab.

### Rolling back

SSH to the VPS, edit `/opt/papergraph/.env` to pin `TAG=` to a previous
timestamped tag, then run `docker compose up -d`. Old images live in GHCR's
package list.

## CI (PRs and pushes)

`.github/workflows/ci.yml` runs on every PR and push to `main`:

- **backend**: `pytest` against the FastAPI app (8 tests covering auth,
  graphs, papers, edges, comments, share links).
- **frontend**: `tsc --noEmit` + `vite build`.
- **docker-build**: builds both images locally to catch Dockerfile
  regressions without pushing.

## Local production-like stack (optional)

To preview the full stack locally — useful for debugging Caddy or Postgres:

```bash
cd infra
cp .env.example .env  # edit values
# Build the images locally instead of pulling from GHCR:
docker compose build --build-arg ...   # not used; instead point IMAGE_PREFIX at local images
```

For everyday dev, use `uvicorn --reload` + `npm run dev` — see the main
[README](README.md).

## Adding a staging environment

To run staging on the same VPS:

1. Pick a domain (e.g. `staging.example.com`) pointing to the same IP.
2. Duplicate `infra/docker-compose.yml` → `infra/docker-compose.staging.yml`
   and rename services (`backend-staging`, `db-staging`, etc.) and volumes.
3. Add an entry to `infra/Caddyfile` for the staging host that reverse-proxies
   to `backend-staging:8000` and serves a separate volume.
4. Add a second deploy workflow keyed off pushes to a `develop` branch.
