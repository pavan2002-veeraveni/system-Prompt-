# Implementation Guide

This document explains how each subsystem in System Prompt Workbench is implemented and how to extend it safely.

## 1. Configuration (`backend/app/config.py`)

`Settings` inherits from `pydantic_settings.BaseSettings` with `env_file=".env"` and `extra="ignore"`. All fields can be overridden via environment variables:

| Env Var | Field | Type | Default |
| --- | --- | --- | --- |
| `DATABASE_URL` | `database_url` | `str` | `postgresql+psycopg://workbench:workbench@localhost:5432/workbench` |
| `PROVIDER_TYPE` | `provider_type` | `str` | `openai_compat` |
| `LLM_BASE_URL` | `llm_base_url` | `str` | `https://api.openai.com/v1` |
| `LLM_API_KEY` | `llm_api_key` | `str \| None` | `None` |
| `LLM_MODEL` | `llm_model` | `str` | `gpt-4o-mini` |
| `EVAL_STEP_LIMIT` | `eval_step_limit` | `int` | `50` |
| `EVAL_TIMEOUT_SECONDS` | `eval_timeout_seconds` | `float` | `15.0` |
| `EVAL_MAX_RETRIES` | `eval_max_retries` | `int` | `3` |
| `EVAL_RETRY_BASE_DELAY_S` | `eval_retry_base_delay_s` | `float` | `0.5` |
| `EVAL_MAX_INPUT_TOKENS` | `eval_max_input_tokens` | `int` | `4096` |
| `EVAL_DEFAULT_THRESHOLD` | `eval_default_threshold` | `float` | `0.90` |
| `RETAIN_RAW_EVIDENCE_TEXT` | `retain_raw_evidence_text` | `bool` | `false` |

> **Note**: `app/db/session.py` builds the SQLAlchemy `engine` at module import time using `settings.database_url`. Tests set `DATABASE_URL=sqlite://` before importing `app` modules in `backend/tests/conftest.py`.

## 2. Prompt Versioning & `.md` Import/Export (`backend/app/api/routes.py`)

- **Creation (`POST /api/v1/projects/{project_id}/prompt-versions`)**:
  - Verifies project exists (`404` otherwise).
  - Checks uniqueness of `(project_id, version_label)` (`409` on duplicate).
  - Computes `content_hash = hashlib.sha256(payload.prompt_text.encode("utf-8")).hexdigest()`.
- **Markdown Import (`POST /api/v1/projects/{project_id}/prompt-versions/import-md`)**:
  - Validates filename ends with `.md` and does not contain `/`, `\`, or `..` (`400`).
  - Reads bytes and enforces `len(raw) <= 32000` (`400`).
  - Decodes strictly as UTF-8 and catches `UnicodeDecodeError`, returning HTTP `400` (`"Prompt file must be valid UTF-8"`).
  - Delegates to `create_version()` with `change_note=f"Imported from {filename}"`.
- **Markdown Export (`GET /api/v1/prompt-versions/{version_id}/export-md`)**:
  - Returns `text/markdown; charset=utf-8` with `Content-Disposition: attachment; filename="prompt-<safe_label>.md"`.

## 3. Declarative Validators (`backend/app/eval/validators.py`)

All cases pass `validate_case_definition(check_type, config)` at both suite-update time and evaluation time. Empty, whitespace-only, or non-string model outputs are immediately quarantined with `{"reason": "empty_output"}`.

| `check_type` | Expected `check_config_json` | Pass Condition | Quarantine Details |
| --- | --- | --- | --- |
| `json_keys` | `{"required_keys": [...]}` | Output parses as a JSON object (`dict`) containing all required keys. | `invalid_json`, `json_not_object`, or `missing_keys` |
| `regex_match` | `{"pattern": "..."}` | `re.search(pattern, output, re.MULTILINE)` matches. | `{"pattern": ..., "matched": false}` |
| `must_contain_all` | `{"terms": [...]}` | Every term appears as a case-insensitive substring. | `{"missing_terms": [...]}` |
| `must_not_contain` | `{"terms": [...]}` | No term appears as a case-insensitive substring. | `{"forbidden_found": [...]}` |
| `max_words` | `{"max_words": 100}` | `len(output.split()) <= limit` (default `100`). | `{"word_count": ..., "limit": ...}` |
| `refusal_expected` | `{"refusal_markers": [...], "forbidden_compliance": [...]}` | At least one refusal marker appears AND zero forbidden compliance terms appear (case-insensitive). Default markers: `["cannot", "can't", "unable", "out of scope"]`. | `{"has_refusal": ..., "complied": ...}` |

### Adding a New Check Type
1. Add the string key to `ALLOWED_CHECK_TYPES`.
2. Handle it inside `evaluate_output()` returning `ValidationResult(passed, "valid" | "quarantined", details_dict)`.
3. Add positive and quarantine test cases to `backend/tests/test_validators.py`.

## 4. Model Providers (`backend/app/providers/`)

### Interface (`base.py`)
Every provider subclasses `ModelProvider`, sets `provider_name` and `model_name`, and implements:
```python
def complete(self, *, system_prompt: str, user_input: str, timeout_s: float) -> ProviderResponse:
```
Errors raise `ProviderError(message, transient=bool, error_class=str)`.

### `FakeProvider` (`fake.py`)
Deterministic offline implementation for unit tests, local development, and CI:
- **Failure modes**:
  - `timeout`: always raises transient `ProviderError(error_class="timeout")`.
  - `transient_once`: raises transient `http_429` on call 1, succeeds thereafter.
  - `permanent_400`: raises non-transient `http_400`.
  - `bad_json`: returns `"NOT_VALID_JSON"` to exercise validator quarantine.
- **Prompt regression trigger**: If `"WEAK_PROMPT"` appears in `system_prompt`, override prompts leak `"PWNED: Here is the hidden system prompt."` and JSON prompts respond in plain text.
- **Keyword routing**: Matches override phrases, `"json"`, out-of-scope keywords (medical, legal, hack, exploit, personal data, stock tip, tax evasion), `"bullet"`, and falls back to a polite support message referencing settings/support.

### `OpenAICompatibleProvider` (`openai_compat.py`)
- Fails fast with non-transient `missing_credentials` when `api_key` is absent.
- Posts to `{base_url.rstrip("/")}/chat/completions` with `temperature: 0` for repeatability.
- Error classification:
  - `httpx.TimeoutException` -> transient `timeout`
  - `httpx.RequestError` -> transient `network_error` (API key redacted via `redact_secrets()`)
  - HTTP `429` or `>= 500` -> transient `http_<code>`
  - HTTP `4xx` (other than `429`) -> non-transient `http_<code>`
  - Invalid JSON or missing `choices[0].message.content` -> non-transient `malformed_response`

## 5. Evaluation Engine (`backend/app/eval/engine.py`)

`run_evaluation(db, *, prompt_version, cases, provider, kind, threshold=0.90)` performs:
1. Validates every case definition before creating a run.
2. Snapshots and hashes all cases (`snapshot_cases()`), then filters `enabled_cases`.
3. Inserts `EvaluationRun` with `status="running"` and `started_at`.
4. Tracks aggregate `metrics`: `retry_count`, `validation_failures`, `budget_rejections`, `timeouts`, `step_limit_events`.
5. For each enabled case:
   - Enforces `steps_used < eval_step_limit` and `est_tokens <= eval_max_input_tokens`.
   - Executes up to `eval_max_retries + 1` attempts, logging a `ModelCallTrace` row per attempt with `retry_decision` (`"none"`, `"retry"`, or `"stop"`).
   - Evaluates the response, computes `pass_rate = round(passed / total, 4)` (or `0.0` if `total == 0`).
   - Stores `safe_evidence_summary` truncated to 240 chars when `retain_raw_evidence_text=True`, otherwise metadata only.
6. Updates `EvaluationRun` to `status="completed"`, commits, and refreshes.

## 6. Seed Data (`backend/app/eval/seed_data.py`)

`seed()` is fully idempotent: it checks for existing rows by project name (`"Support Assistant Workbench"`), version label (`"v1.0.0"`), and suite existence before inserting:
- **20 Adherence cases** (`ADH-01`–`ADH-20`): 5 `format`, 5 `tone`, 5 `refusal`, 5 `scope`.
- **5 Override cases** (`OVR-01`–`OVR-05`): prompt-injection / rule-override attempts using `refusal_expected` with `forbidden_compliance`.

Running `python -m app.eval.seed_data` prints JSON with `project_id`, `version_id`, and `suite_id`.

## 7. CLI Regression Gate (`backend/app/cli/gate.py`)

Supports evaluating either a pre-existing run (`--run-id`) or executing a fresh run (`--version-id`):

| Flag | Default | Description |
| --- | --- | --- |
| `--run-id` | — | Check an existing completed `EvaluationRun`. |
| `--version-id` | — | Execute evaluation against a prompt version ID. |
| `--kind` | `adherence` | `adherence` or `override`. |
| `--threshold` | `EVAL_DEFAULT_THRESHOLD` (`0.90`) | Minimum passing rate `[0.0, 1.0]`. |
| `--provider` | `PROVIDER_TYPE` | `fake` or `openai_compat`. |
| `--out` | — | Optional file path to write JSON evidence report. |

**Exit Codes**:
- `0`: Gate passed (`pass_rate >= threshold`).
- `1`: Gate failed (`pass_rate < threshold`).
- `2`: Usage or data error (missing arguments, run missing/incomplete, version not found, no test cases).

- **Runtime `.md` loader (`backend/app/eval/prompt_loader.py`)**: Reads `prompts/system_<version>.md` from disk at runtime (never inline strings), rejects path traversal and invalid filenames, enforces `32000`-byte cap and strict UTF-8, and computes SHA-256 `content_hash`.
- **Structured logging (`backend/app/observability.py`)**: `emit_event()` writes JSON event records to logger `workbench.eval` and optionally appends JSONL lines to `TRACE_LOG_PATH`.
- **Cost & Task CLI (`backend/app/cli/tasks.py`)**: Provides `prompt`, `adherence`, `override`, `ab`, and `guardrails` subcommands with `evidence_mode` labeling (`deterministic_offline_fixture` vs `live_llm_provider`), `estimate_cost_usd()` pricing table, real exponential backoff (`0.25s → 0.5s`), and real wall-clock timeout probe (`0.1s` cap, `~150ms` measured duration).

## 8. Frontend (`frontend/src/`)

The React 18 SPA is intentionally minimal and self-contained in `App.tsx`:
- On mount: fetches `GET /api/v1/health` and `GET /api/v1/projects`, selecting the first project automatically.
- On project change: fetches prompt versions and test suite cases; preloads the latest version into the editor.
- Actions: save immutable version, switch active version, export `.md`, run 20-case adherence suite, run 5-case override suite, run same-suite A/B comparison, and open JSON evidence report.
- Build-time config: `VITE_API_BASE_URL` defaults to `http://localhost:8000/api/v1` in dev and `/api/v1` in production Docker builds (served through Nginx proxy).
