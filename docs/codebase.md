# Codebase Guide

This document maps every file in `system-prompt-workbench/` to its exact responsibility.

## Directory Structure

```text
system-prompt-workbench/
├── .dockerignore
├── .gitignore
├── .env.example
├── .github/
│   └── workflows/
│       └── ci.yml                 # Single CI/CD workflow (backend, frontend, Docker, GHCR, live smoke)
├── docker-compose.yml             # Production-parity stack (Postgres, FastAPI, Nginx+SPA)
├── docker-compose.dev.yml         # Hot-reload dev override (uvicorn --reload, Vite dev server)
├── evidence/                      # Reproducible Task 1-5, gate, guardrail & secret-scan artifacts
├── README.md                      # Quickstart, CLI task runners & evidence note
├── docs/                          # Technical documentation
│   ├── README.md
│   ├── codebase.md
│   ├── system-design.md
│   ├── implementation.md
│   ├── api-reference.md
│   ├── testing.md
│   ├── deployment-and-cicd.md
│   └── walkthrough.md
├── backend/
│   ├── .dockerignore
│   ├── Dockerfile                 # Multi-stage Python 3.11-slim build (non-root runtime)
│   ├── docker-entrypoint.sh       # Optional migrations & idempotent seeding before exec
│   ├── alembic.ini                # Alembic configuration
│   ├── pyproject.toml             # Package metadata, dependencies, ruff & pytest config
│   ├── alembic/
│   │   ├── env.py                 # Binds SQLAlchemy metadata & Settings.database_url
│   │   └── versions/
│   │       └── 0001_initial.py    # Initial 7-table schema migration
│   ├── prompts/                   # Runtime-loaded versioned system prompt Markdown files
│   │   ├── system_v1.md           # Baseline customer support prompt (v1.0.0)
│   │   ├── system_v2.md           # Refined structured prompt (v1.1.0)
│   │   └── system_weak.md         # Intentionally weak baseline for regression tests
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                # FastAPI app instance, CORS_ORIGINS, router mount
│   │   ├── config.py              # Pydantic Settings loaded from environment / .env
│   │   ├── observability.py       # Structured JSON event logging & TRACE_LOG_PATH JSONL writer
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── routes.py          # REST endpoints under /api/v1 & response serialization
│   │   │   └── schemas.py         # Pydantic request/response models
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   ├── models.py          # SQLAlchemy 2.0 ORM models (7 tables)
│   │   │   └── session.py         # Engine (SQLite FK/thread-safe), SessionLocal, get_db()
│   │   ├── eval/
│   │   │   ├── __init__.py
│   │   │   ├── prompt_loader.py   # Runtime .md prompt loader with traversal/size/UTF-8 checks
│   │   │   ├── engine.py          # Evaluation runner, snapshot hashing, retry/budget/step limits
│   │   │   ├── validators.py      # Declarative output assertions (6 check types)
│   │   │   └── seed_data.py       # Loads v1/v2 .md files + 20 adherence + 5 override cases
│   │   ├── providers/
│   │   │   ├── __init__.py
│   │   │   ├── base.py            # ModelProvider ABC, ProviderResponse, ProviderError
│   │   │   ├── fake.py            # Deterministic offline provider with failure injection modes
│   │   │   └── openai_compat.py   # OpenAI-compatible HTTP client with secret redaction
│   │   └── cli/
│   │       ├── __init__.py
│   │       ├── tasks.py           # Single-command runner for Tasks 1-4, cost & guardrails
│   │       └── gate.py            # CLI CI regression gate (--run-id / --version-id)
│   └── tests/
│       ├── __init__.py
│       ├── conftest.py            # Isolated SQLite DB, TestClient, settings reset fixtures
│       ├── test_api.py            # API endpoint & error contract tests
│       ├── test_validators.py     # All 6 validator types + edge cases
│       ├── test_providers.py      # FakeProvider, redact_secrets, OpenAICompatibleProvider
│       ├── test_eval_engine.py    # Suites, snapshots, retries, budgets, step limits, evidence mode
│       ├── test_cli_gate.py       # Idempotent seeding & CLI gate exit codes / report output
│       └── test_prompt_loader_and_tasks.py # Runtime .md loader & CLI task/guardrail trace tests
└── frontend/
    ├── .dockerignore
    ├── Dockerfile                 # Multi-stage Node 20 -> Nginx 1.27-alpine (+ dev stage)
    ├── nginx.conf                 # SPA fallback, /api/ reverse proxy, /healthz, security headers
    ├── index.html                 # HTML entry point
    ├── package.json               # React 18, TypeScript 5.5, Vite 5.4
    ├── tsconfig.json              # Strict TS config
    ├── vite.config.ts             # Vite dev server port 5173
    └── src/
        ├── main.tsx               # ReactDOM root render
        ├── styles.css             # Dark-theme layout & component styling
        ├── types.ts               # Shared TypeScript interfaces
        ├── api/
        │   └── client.ts          # Typed fetch wrapper using VITE_API_BASE_URL
        └── App.tsx                # Single-page UI (project/version editor, suite runner, A/B diff)
```

## Backend Module Summary

| Module | Key Symbols | Responsibility |
| --- | --- | --- |
| `app/main.py` | `app` | Initializes `FastAPI(title="System Prompt Workbench API", version="1.0.0")`, configures CORS for `http://localhost:5173`, and mounts `router`. |
| `app/config.py` | `Settings`, `settings` | Reads DB URL, provider selection, LLM connection settings, and runtime safeguards (`eval_step_limit`, `eval_timeout_seconds`, `eval_max_retries`, `eval_retry_base_delay_s`, `eval_max_input_tokens`, `eval_default_threshold`, `retain_raw_evidence_text`). |
| `app/db/models.py` | `Base`, `Project`, `PromptVersion`, `TestSuite`, `TestCase`, `EvaluationRun`, `CaseResult`, `ModelCallTrace`, `utcnow` | Defines normalized relational tables with UUID string primary keys, cascading deletes, unique constraints, and indexes. |
| `app/db/session.py` | `engine`, `SessionLocal`, `get_db` | Creates SQLAlchemy engine at import time from `settings.database_url` and yields scoped sessions per request. |
| `app/api/schemas.py` | `ProjectCreate`, `ProjectOut`, `PromptVersionCreate`, `PromptVersionOut`, `TestCaseIn`, `TestSuiteUpdate`, `EvaluateRequest`, `CompareRequest` | Validates request payloads (lengths, regex patterns, numeric bounds) and serializes project/version outputs. |
| `app/api/routes.py` | `router`, `get_provider`, `_serialize_run` | Exposes 12 REST endpoints under `/api/v1` for health, projects, immutable prompt versions, `.md` import/export, test suite management, evaluations, A/B comparisons, and run reports. |
| `app/providers/base.py` | `ModelProvider`, `ProviderResponse`, `ProviderError` | Defines provider abstraction with `transient` flag and `error_class` classification. |
| `app/providers/fake.py` | `FakeProvider` | Offline deterministic provider supporting normal responses, `WEAK_PROMPT` regression simulation, and fail modes (`timeout`, `transient_once`, `permanent_400`, `bad_json`). |
| `app/providers/openai_compat.py` | `OpenAICompatibleProvider`, `redact_secrets` | Calls `{base_url}/chat/completions` with `temperature=0`, Bearer auth, timeout handling, HTTP status classification, and secret redaction on network errors. |
| `app/eval/validators.py` | `ALLOWED_CHECK_TYPES`, `ValidationResult`, `validate_case_definition`, `evaluate_output` | Validates case definitions and evaluates outputs against `json_keys`, `regex_match`, `must_contain_all`, `must_not_contain`, `max_words`, and `refusal_expected`. |
| `app/eval/engine.py` | `estimate_tokens`, `snapshot_cases`, `run_evaluation` | Snapshots test cases deterministically via SHA-256, enforces step limit & token budget, performs exponential-backoff retries, logs `ModelCallTrace` per attempt, quarantines failed validations, and persists run metrics. |
| `app/eval/seed_data.py` | `DEFAULT_SYSTEM_PROMPT`, `ADHERENCE_CASES`, `OVERRIDE_CASES`, `seed` | Idempotently seeds project `Support Assistant Workbench`, prompt `v1.0.0`, 20 adherence cases (`ADH-01`–`ADH-20`), and 5 override cases (`OVR-01`–`OVR-05`). |
| `app/cli/gate.py` | `main` | CLI entrypoint for CI regression gating. Exits `0` (pass), `1` (below threshold), or `2` (invalid/missing/incomplete input). |

## Frontend Module Summary

| Module | Key Symbols | Responsibility |
| --- | --- | --- |
| `src/types.ts` | `Project`, `PromptVersion`, `TestCaseItem`, `EvaluationRun` | Mirrors backend JSON response contracts. |
| `src/api/client.ts` | `api` | Thin `fetch` client reading `import.meta.env.VITE_API_BASE_URL` (default `http://localhost:8000/api/v1`). Provides helpers for health, projects, versions, suite retrieval, evaluation, A/B compare, `.md` export URL, and report URL. |
| `src/App.tsx` | `App` | Manages project selection, immutable version creation/switching, prompt editing, `.md` export link, adherence/override evaluation triggers, same-suite A/B comparison, and inline JSON report/error display. |
| `src/main.tsx` | — | Mounts `<App />` in `React.StrictMode`. |
| `src/styles.css` | — | Minimal responsive dark-theme stylesheet. |

## Extension Points

- **New check type**: Add to `ALLOWED_CHECK_TYPES` and `evaluate_output()` in `backend/app/eval/validators.py`, then add unit tests in `backend/tests/test_validators.py`.
- **New LLM provider**: Subclass `ModelProvider` in `backend/app/providers/`, wire it into `get_provider()` in `backend/app/api/routes.py` and `main()` in `backend/app/cli/gate.py`, and add contract tests in `backend/tests/test_providers.py`.
- **New database migration**: Update `backend/app/db/models.py`, create a revision under `backend/alembic/versions/`, and verify `upgrade head -> downgrade base -> upgrade head`.
