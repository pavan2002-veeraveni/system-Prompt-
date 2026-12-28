# Deployment & CI/CD Guide

## 1. Docker Architecture

### Backend (`backend/Dockerfile`)
- **Stage 1 (`builder`)**: `python:3.11-slim` builds an isolated virtual environment at `/opt/venv` and installs the package cleanly (`pip install .`, non-editable).
- **Stage 2 (`runtime`)**: Copies only `/opt/venv`, `pyproject.toml`, `alembic.ini`, `alembic/`, `app/`, and `docker-entrypoint.sh`. Runs as non-root `appuser` (UID `10001`).
- **Entrypoint (`backend/docker-entrypoint.sh`)**:
  - Runs `alembic upgrade head` when `RUN_MIGRATIONS=true` (default).
  - Runs `python -m app.eval.seed_data` when `AUTO_SEED=true` (default `false`; enabled in dev override).
  - Uses `exec "$@"` so `SIGTERM`/`SIGINT` reach `uvicorn` directly.
- **Healthcheck**: Python `urllib.request` probe against `http://127.0.0.1:8000/api/v1/health` (no extra OS packages required).

### Frontend (`frontend/Dockerfile` + `frontend/nginx.conf`)
- **Stage 1 (`deps`)**: `node:20-alpine` runs `npm ci` when `package-lock.json` is present, otherwise `npm install`.
- **Stage 2 (`dev`)**: Vite dev server on port `5173` (targeted by `docker-compose.dev.yml`).
- **Stage 3 (`build`)**: Compiles TypeScript and Vite production bundle with build-time `ARG VITE_API_BASE_URL=/api/v1`.
- **Stage 4 (`runtime`)**: `nginx:1.27-alpine` serving `/app/dist` on port `80` with:
  - `/healthz` returning `200 ok` for container healthchecks.
  - `/api/` reverse-proxied to `http://backend:8000/api/` (`proxy_read_timeout 120s`).
  - Gzip compression, immutable caching for `/assets/`, SPA fallback to `/index.html`, and security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

## 2. Running with Docker Compose

### Production-Parity Stack (`docker-compose.yml`)
```bash
cp .env.example .env
# Set PROVIDER_TYPE=fake for offline mode, or set LLM_API_KEY for openai_compat
docker compose up -d --build --wait
```
Endpoints:
- Frontend UI: `http://localhost:5173`
- Backend API: `http://localhost:8000/api/v1/health`
- Proxied API: `http://localhost:5173/api/v1/health`
- PostgreSQL: `localhost:5432`

Optional initial seed inside the running stack:
```bash
docker compose exec backend python -m app.eval.seed_data
```

Tear down (add `-v` to wipe PostgreSQL volume):
```bash
docker compose down
```

### Hot-Reload Development Stack (`docker-compose.dev.yml`)
```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```
Changes to `backend/app`, `backend/alembic`, and `frontend/src` reload automatically, and `AUTO_SEED=true` seeds default data on startup.

## 3. Single CI/CD Pipeline (`.github/workflows/ci.yml`)

A single workflow (`System Prompt Workbench CI/CD`) orchestrates validation, testing, container verification, image publishing, and optional live smoke testing.

```mermaid
flowchart LR
    T["push (main / v*) | PR (main) | workflow_dispatch"] --> B["backend-ci"]
    T --> F["frontend-ci"]
    B --> D["docker-smoke-and-publish"]
    F --> D
    B --> L["live-provider-smoke (manual)"]
    F --> L
```

### Triggers & Controls
- `push` to `main` and semver tags `v*.*.*` — runs full CI + Compose smoke test + publishes images to GHCR.
- `pull_request` to `main` — runs full CI + Compose smoke test (no registry push).
- `workflow_dispatch` — supports boolean input `run_live_smoke` (default `false`) to run the live OpenAI-compatible regression gate.
- `concurrency` cancels superseded runs on the same branch/PR ref.

### Job Breakdown

| Job | Responsibilities | Artifacts / Output |
| --- | --- | --- |
| `backend-ci` | Postgres 16 service, `ruff check app tests`, Alembic `upgrade -> downgrade -> upgrade`, idempotent seed check, full `pytest` suite, deterministic `adherence` & `override` gates (`>= 0.90`). | `evaluation-evidence` (14 days): `pytest-report.xml`, `gate-adherence.json`, `gate-override.json` |
| `frontend-ci` | Node 20 install, `npx tsc --noEmit`, production `npm run build` with `VITE_API_BASE_URL=/api/v1`. | `frontend-dist` (7 days): `frontend/dist/` |
| `docker-smoke-and-publish` | Validates both Compose files, boots full production stack with `PROVIDER_TYPE=fake`, checks backend health, frontend `/healthz`, Nginx `/api/v1/health` proxy, and runs `seed_data`. On `push` to `main`/`v*`, builds & pushes `backend` and `frontend` images to GHCR with GHA layer caching. | `ghcr.io/<owner>/<repo>-backend` and `ghcr.io/<owner>/<repo>-frontend` (`latest`, `sha-<short>`, semver tags) |
| `live-provider-smoke` | Runs only on manual dispatch with `run_live_smoke=true`. Validates `LLM_API_KEY`, runs live `openai_compat` adherence gate (`>= 0.90`) against isolated SQLite DB. | `live-smoke-evidence` (14 days) |

## 4. Required GitHub Secrets & Variables

| Name | Type | Required For | Default |
| --- | --- | --- | --- |
| `GITHUB_TOKEN` | Built-in | GHCR image push on `main`/tag pushes (`packages: write`) | Automatic |
| `LLM_API_KEY` | Secret | Manual `live-provider-smoke` job | None |
| `LLM_BASE_URL` | Variable | Manual `live-provider-smoke` job | `https://api.openai.com/v1` |
| `LLM_MODEL` | Variable | Manual `live-provider-smoke` job | `gpt-4o-mini` |

## 5. Troubleshooting

- **Windows CRLF in `docker-entrypoint.sh`**: Both the file itself uses LF and `backend/Dockerfile` runs `sed -i 's/\r$//'` during image build.
- **Port `5173` or `8000` already in use**: Stop conflicting local servers or adjust host port mappings in `docker-compose.yml`.
- **Backend waits on Postgres**: `depends_on` waits for `pg_isready` healthcheck before starting `backend`; verify `POSTGRES_USER` and `POSTGRES_DB` match `DATABASE_URL`.
- **Missing `.env` file**: `docker-compose.yml` uses `required: false` on `env_file`, so the stack boots with safe defaults even before `.env` is created. Set `PROVIDER_TYPE=fake` in `.env` if you do not have an `LLM_API_KEY`.
- **GHCR push permission denied**: Ensure repository Settings -> Actions -> General -> Workflow permissions allows read/write (or the job's `packages: write` permission is permitted by the org).
