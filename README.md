# System Prompt Workbench (Topic 5)

Full-stack workbench for authoring immutable versioned system prompts stored as `.md` files (`backend/prompts/`), running a 20-case adherence suite and 5-case override suite, performing same-suite A/B comparisons with token/cost metrics, enforcing a 90% CI regression gate, and emitting structured JSONL traces for all runtime guardrails.

## Architecture

```mermaid
flowchart LR
    FE["Frontend (React + Vite / Nginx)"] -->|"/api/v1/*"| API["Backend API (FastAPI)"]
    API --> EVAL["Evaluation Engine & Scorer"]
    CLI["CLI Tasks & CI Gate (app.cli.*)"] --> EVAL
    FILES["Versioned .md Prompts (backend/prompts/)"] --> EVAL
    EVAL <--> PROV["Model Provider Adapter (fake | openai_compat)"]
    EVAL <--> DB[("PostgreSQL 16 (SQLite for local CLI/tests)")]
    EVAL --> REP["Evidence Reports & JSONL Traces"]
```

## Documentation

- [docs/README.md](docs/README.md) — Documentation index
- [docs/codebase.md](docs/codebase.md) — Full directory & module guide
- [docs/system-design.md](docs/system-design.md) — Architecture, ER diagram, safeguards & security model
- [docs/implementation.md](docs/implementation.md) — Detailed subsystem implementation guide
- [docs/api-reference.md](docs/api-reference.md) — REST API contract for `/api/v1/*`
- [docs/testing.md](docs/testing.md) — Test strategy & full 61-test catalog
- [docs/deployment-and-cicd.md](docs/deployment-and-cicd.md) — Dockerfiles, Compose, and single CI/CD workflow
- [docs/walkthrough.md](docs/walkthrough.md) — 5-minute assessment walkthrough & evidence index

## Quickstart (Docker Compose)

```bash
cp .env.example .env
# Set PROVIDER_TYPE=fake for offline mode, or supply LLM_API_KEY for openai_compat
docker compose up -d --build --wait
docker compose exec backend python -m app.eval.seed_data
```

Open `http://localhost:5173` (Nginx proxies `/api/` to `backend:8000`).

## Quickstart (Local Without PostgreSQL)

```bash
# Backend (SQLite + FakeProvider)
cd backend
pip install -e ".[dev]"
DATABASE_URL=sqlite:///./workbench.db PROVIDER_TYPE=fake uvicorn app.main:app --reload --port 8001

# Frontend (in another terminal)
cd frontend
npm install
VITE_API_BASE_URL=http://127.0.0.1:8001/api/v1 npm run dev
```

## Single-Command Topic 5 Task Runners & Tests

Run from `backend/`:

```bash
# Automated tests & lint (61 tests)
pytest -v
ruff check app tests

# Task 1 — Versioned .md prompt files loaded at runtime
python -m app.cli.tasks prompt --out-dir ../evidence

# Task 2 — 20-case adherence suite
python -m app.cli.tasks adherence --version v1 --out-dir ../evidence

# Task 3 — 5-case override suite (pass + fail baseline)
python -m app.cli.tasks override --version v1 --out-dir ../evidence
python -m app.cli.tasks override --version weak --out-dir ../evidence

# Task 4 — Same-suite A/B comparison with token & estimated cost metrics
python -m app.cli.tasks ab --version-a v1 --version-b weak --kind adherence --out-dir ../evidence

# Task 5 — CI regression gate (exits 0 >= 90%, exits 1 < 90%, exits 2 invalid)
python -m app.cli.gate --version-id <VERSION_ID> --kind adherence --provider fake --threshold 0.90 --out ../evidence/gate-pass.json

# Runtime guardrails (real 0.25s -> 0.5s backoff, real timeout, quarantine, token budget, step limit)
python -m app.cli.tasks guardrails --out-dir ../evidence
```

## Evidence Note

All committed artifacts in `evidence/` are explicitly labeled `"evidence_mode": "deterministic_offline_fixture"` because no live `LLM_API_KEY` was supplied in this environment. The `OpenAICompatibleProvider` HTTP client is fully implemented, contract-tested with `httpx.MockTransport`, and wired into the manual `live-provider-smoke` job in `.github/workflows/ci.yml`.
