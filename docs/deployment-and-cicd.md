# Deployment & CI/CD Guide

## 1. Docker Architecture

### Backend (`backend/Dockerfile`)
- **Stage 1 (`builder`)**: `python:3.11-slim` builds `/opt/venv` and installs the package cleanly (`pip install .`, non-editable).
- **Stage 2 (`runtime`)**: Runs as non-root `appuser` (UID `10001`), includes `app/`, `alembic/`, `alembic.ini`, `prompts/`, and `docker-entrypoint.sh`. Supports multi-worker Uvicorn via `WEB_CONCURRENCY`.
- **Entrypoint (`backend/docker-entrypoint.sh`)**: Runs `alembic upgrade head` when `RUN_MIGRATIONS=true`, seeds default data when `AUTO_SEED=true`, then `exec "$@"`.
- **Probes**: Liveness at `GET /api/v1/health` (includes `environment`), DB readiness at `GET /api/v1/ready` (`200` healthy / `503` DB down).

### Frontend (`frontend/Dockerfile` + `frontend/nginx.conf`)
- **Stages**: `deps` → `dev` (Vite dev server) / `build` (TypeScript + Vite 8) → `runtime` (`nginx:1.27-alpine`).
- Serves SPA on port `80`, `/healthz` for container checks, reverse-proxies `/api/` to `http://backend:8000/api/`, sets security headers & gzip.

## 2. Environment Deployment Stacks

| Environment | Env Template | Compose Overlay | Key Settings |
| --- | --- | --- | --- |
| **Development** | `.env.example` | `docker-compose.dev.yml` | Hot reload, `AUTO_SEED=true`, Vite dev server |
| **Staging** | `.env.staging.example` | `docker-compose.staging.yml` | `APP_ENV=staging`, `AUTO_SEED=true`, `LOG_LEVEL=INFO`, 1 worker, pinned GHCR digest |
| **Production** | `.env.production.example` | `docker-compose.prod.yml` | `APP_ENV=production`, `AUTO_SEED=false`, `LOG_LEVEL=WARNING`, 2 workers, `no-new-privileges`, DB port closed, pinned GHCR digest |

### Local Commands
```bash
# Development (hot reload)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

# Staging (from published GHCR digests)
cp .env.staging.example .env
docker compose -f docker-compose.yml -f docker-compose.staging.yml up -d --no-build --wait

# Production (from promoted GHCR digests)
cp .env.production.example .env
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-build --wait
```

## 3. Single Full-Stack CI/CD Pipeline (`.github/workflows/ci.yml`)

```mermaid
flowchart LR
    T["push (staging / main / v*) | PR | dispatch"] --> S["security-and-hygiene"]
    S --> B["backend-ci"]
    S --> F["frontend-ci"]
    B --> D["docker-build-and-publish"]
    F --> D
    D --> STG["deploy-staging (env: staging)"]
    STG --> PRD["deploy-production (env: production)"]
    B --> L["live-provider-smoke (manual)"]
    F --> L
```

### Triggers & Promotion Rules
- `push` to `staging` → CI + GHCR publish + **`deploy-staging`**.
- `push` to `main` or `v*.*.*` tag → CI + GHCR publish + **`deploy-staging`** → **`deploy-production`** (promotes exact same immutable digest).
- `pull_request` to `main` or `staging` → CI + Compose E2E smoke test (no push or deploy).
- `workflow_dispatch` → optional `deploy_target` (`none` / `staging` / `production`) and `run_live_smoke` (`true` / `false`).

### Job Breakdown

| Job | Responsibilities |
| --- | --- |
| `security-and-hygiene` | Secret scan, prompt file presence check, LF line-ending check, single-workflow-file enforcement. |
| `backend-ci` | Postgres 16 service, Ruff lint, Alembic `upgrade -> downgrade -> upgrade`, idempotent seed check, 62 pytest tests (incl. `/api/v1/ready` 200 & 503), Topic 5 CLI Tasks 1–4 + guardrails run, positive adherence/override gates (`>= 90%`), negative weak-prompt gate (`exit 1`), step summary, `evaluation-evidence` artifact. |
| `frontend-ci` | Cached `npm ci`, `npm audit --audit-level=high`, `npx tsc --noEmit`, production `npm run build` (`VITE_API_BASE_URL=/api/v1`), step summary, `frontend-dist` artifact. |
| `docker-build-and-publish` | Validates all 4 Compose overlays, runs full-stack E2E smoke tests through Nginx (`/`, `/healthz`, `/api/v1/health`, `/api/v1/ready`, `/api/v1/prompt-files`, `seed_data`, `/evaluate`, `/runs/{id}/report`, `/compare`), pushes immutable GHCR digests. |
| `deploy-staging` | GitHub `staging` environment: deploys `docker-compose.staging.yml` from pinned GHCR digests (`--no-build`), verifies `environment=staging`, `/ready`, SPA, seeded project, and optional `STAGING_DEPLOY_WEBHOOK_URL`. |
| `deploy-production` | GitHub `production` environment (supports manual approval reviewers): promotes exact same GHCR digest via `docker-compose.prod.yml`, verifies `environment=production`, `/ready`, SPA, DB port closed, optional `PROD_DEPLOY_WEBHOOK_URL`, prints rollback command. |
| `live-provider-smoke` | Manual `workflow_dispatch` only (`run_live_smoke=true`): validates `LLM_API_KEY` and runs live `openai_compat` adherence gate (`>= 90%`). |

## 4. Required GitHub Secrets & Variables

| Name | Type | Required For | Default |
| --- | --- | --- | --- |
| `GITHUB_TOKEN` | Built-in | GHCR push/pull (`packages: write` / `read`) | Automatic |
| `STAGING_URL` | Variable | Environment URL badge for `deploy-staging` | Empty |
| `STAGING_DEPLOY_WEBHOOK_URL` | Variable | Optional remote staging deploy trigger | Skipped if unset |
| `PRODUCTION_URL` | Variable | Environment URL badge for `deploy-production` | Empty |
| `PROD_DEPLOY_WEBHOOK_URL` | Variable | Optional remote production deploy trigger | Skipped if unset |
| `LLM_API_KEY` | Secret | Manual `live-provider-smoke` job | None |
| `LLM_BASE_URL` | Variable | Manual `live-provider-smoke` job | `https://api.openai.com/v1` |
| `LLM_MODEL` | Variable | Manual `live-provider-smoke` job | `gpt-4o-mini` |
