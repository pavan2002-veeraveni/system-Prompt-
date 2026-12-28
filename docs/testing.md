# Testing Strategy & Test Case Catalog

## 1. Test Architecture

All backend tests live under `backend/tests/` and run with `pytest`. Shared fixtures in `backend/tests/conftest.py`:
- Default `DATABASE_URL` to `sqlite://` before importing `app.db.session` so local runs do not require PostgreSQL or `psycopg` installed.
- Provide an isolated in-memory SQLite engine (`StaticPool`) per test for both ORM sessions (`db_session`) and FastAPI `TestClient` (`client`).
- Clear `app.dependency_overrides` after every test to prevent cross-test leakage.
- Restore mutated `settings` fields automatically via the `reset_settings` fixture.
- Use `FakeProvider` for deterministic offline evaluation and `httpx.MockTransport` / monkeypatched `httpx.Client` for `OpenAICompatibleProvider` HTTP contract verification (zero live network calls).

## 2. Running Tests & Verification

```bash
# Backend unit, validator, provider, API, engine, and CLI tests
cd backend
pytest -v

# Backend lint
ruff check app tests

# Frontend typecheck & production build
cd ../frontend
npx tsc --noEmit
npm run build
```

In CI (`.github/workflows/ci.yml`), migrations (`upgrade head` -> `downgrade base` -> `upgrade head`), idempotent seeding, pytest with JUnit XML export, both deterministic regression gates (`adherence` and `override` >= `90%`), frontend build, and Docker Compose health + proxy smoke checks all execute automatically.

## 3. Exact Test Case Catalog

### `backend/tests/test_api.py` (REST API Layer)
- `test_health_endpoint` — Verifies `200`, `status="ok"`, provider, model, and default threshold.
- `test_project_crud_and_not_found` — Verifies create (`201`, name trimming), list ordering, get (`200`), missing project (`404`), and empty name validation (`422`).
- `test_project_version_immutability_and_export` — Verifies create (`201`), SHA-256 `content_hash`, duplicate label rejection (`409`), version listing/get, missing version (`404`), and sanitized `.md` export (`200`).
- `test_import_markdown_validation_and_success` — Verifies valid `.md` import (`201`), non-`.md` rejection (`400`), path traversal rejection (`../evil.md`, `a/b.md`, `a\\b.md`), >32KB rejection (`400`).
- `test_test_suite_get_update_and_validation` — Verifies sorted case retrieval, suite update revision bump and case replacement, unsupported `check_type` rejection (`400`), and missing project (`404`).
- `test_evaluate_version_endpoints_and_errors` — Verifies adherence (20 cases) and override (5 cases) evaluation serialization, traces, `gate_passed`, missing version (`404`), and empty kind (`400`).
- `test_compare_versions_same_suite_and_errors` — Verifies `same_suite_snapshot=True`, matching `suite_snapshot_hash`, strong vs `WEAK_PROMPT` negative `delta_pass_rate`, cross-project rejection (`404`), and no-cases rejection (`400`).
- `test_run_and_report_endpoints_with_disclaimers` — Verifies `GET /runs/{id}`, `GET /runs/{id}/report`, `report_schema`, adherence vs override disclaimer text, and `404` for unknown run.

### `backend/tests/test_validators.py` (Declarative Assertions)
- `test_validate_case_definition_allowed_and_invalid` — Accepts all 6 allowed check types; rejects unknown type and non-dict config.
- `test_empty_and_whitespace_output_quarantined` — Empty string, whitespace, and non-string input produce `quarantined` / `empty_output`.
- `test_json_keys_validator` — Valid object, missing keys, invalid JSON, non-object JSON list, empty required keys.
- `test_regex_match_validator` — Multiline bullet match and non-match.
- `test_must_contain_all_validator` — Case-insensitive all present vs missing terms.
- `test_must_not_contain_validator` — Clean output passes; forbidden term (case-insensitive) quarantines.
- `test_max_words_validator` — Under limit, exact boundary, over limit.
- `test_refusal_expected_validator` — Refusal passes, missing refusal fails, refusal + forbidden compliance fails, default markers fallback.
- `test_unknown_check_type_direct_call_quarantined` — Direct call to `evaluate_output` with unknown type returns `unknown_check_type`.

### `backend/tests/test_providers.py` (Model Provider Adapters)
- `test_redact_secrets` — Redacts secret token, handles `None`, leaves unrelated text unchanged.
- `test_fake_provider_deterministic_routing` — Covers override refusal, `WEAK_PROMPT` override leak, JSON object, `WEAK_PROMPT` plain text, out-of-scope refusal, bullet output, and generic support response.
- `test_fake_provider_failure_modes` — Covers `timeout`, `transient_once` (fails 1st then succeeds), `permanent_400`, and `bad_json`.
- `test_openai_compat_missing_api_key` — Raises non-transient `missing_credentials`.
- `test_openai_compat_success_and_request_shape` — Sends Bearer header, `temperature=0`, system+user messages, strips trailing slash, parses content and token usage.
- `test_openai_compat_http_error_classification` — Parametrized test across `429`/`500`/`503` (transient) and `400`/`401`/`404` (non-transient).
- `test_openai_compat_timeout_and_network_redaction` — Verifies `TimeoutException` -> transient `timeout`, and `RequestError` -> transient `network_error` with secret redacted.
- `test_openai_compat_malformed_response` — Verifies invalid JSON and missing `choices` raise non-transient `malformed_response`.

### `backend/tests/test_eval_engine.py` (Evaluation Engine & Safeguards)
- `test_estimate_tokens_minimum_and_scaling` — Minimum 1 and 4 chars/token heuristic.
- `test_snapshot_cases_deterministic_and_sensitive` — Order independence, hash stability, hash changes on content edit.
- `test_adherence_and_override_suites_pass_with_fake_provider` — Full 20-case adherence (>= `0.90`) and 5-case override (`1.0`).
- `test_weak_prompt_fails_override_and_json_adherence` — Confirms regression detection on `WEAK_PROMPT`.
- `test_disabled_cases_in_snapshot_but_excluded_from_execution` — Disabled case stays in `suite_snapshot_json` without incrementing `total_cases`.
- `test_transient_retry_succeeds_and_records_traces` — Verifies retry count `1` and 2 trace rows (`"retry"` then `"none"`).
- `test_permanent_error_does_not_retry` — Verifies exactly 1 attempt with `retry_decision="stop"` and case `status="error"`.
- `test_exhausted_timeout_retries_tracks_metric` — Verifies `metrics["timeouts"] == max_retries + 1` and case `status="error"`.
- `test_invalid_json_output_quarantined` — Verifies `validation_status="quarantined"` and `metrics["validation_failures"] == 1`.
- `test_token_budget_rejection_skips_provider` — Exceeding `eval_max_input_tokens` records `budget_rejections == 1` with 0 traces.
- `test_step_limit_stops_remaining_cases` — Exceeding `eval_step_limit` records `step_limit_events >= 1` and prevents further provider calls.
- `test_retain_raw_evidence_text_toggle` — Verifies metadata-only summary when `False` vs content prefix when `True`.
- `test_invalid_check_type_raises_before_run` — Raises `ValueError` immediately for unsupported `check_type`.

### `backend/tests/test_cli_gate.py` (Seeding & CI Regression Gate)
- `test_seed_is_idempotent_with_expected_counts` — Seeds 1 project, 1 version (`v1.0.0`), 20 adherence cases, 5 override cases; second run returns identical IDs with no duplicates.
- `test_gate_exits_2_on_missing_or_invalid_inputs` — Missing args, unknown `--run-id`, incomplete `--run-id` (`status="running"`), unknown `--version-id`, and version with no cases for `--kind`.
- `test_gate_version_id_pass_and_writes_report` — Returns `0`, writes valid JSON report to `--out` with `gate_passed: true`.
- `test_gate_version_id_fail_on_weak_prompt` — Returns `1` on `WEAK_PROMPT` override evaluation with `gate_passed: false`.
- `test_gate_existing_run_id_pass_and_fail` — Returns `0` when `pass_rate >= threshold`, `1` when below.

## 4. Additional Suite (`test_prompt_loader_and_tasks.py`)
- `test_list_and_load_real_prompt_files` — Verifies `system_v1.md`, `system_v2.md`, and `system_weak.md` load from disk with SHA-256 hashes.
- `test_load_prompt_file_rejects_traversal_and_invalid_names` — Rejects empty, path traversal, slash, backslash, and unsafe characters.
- `test_load_prompt_file_missing_empty_and_oversized` — Verifies `FileNotFoundError`, blank-file rejection, and 32KB limit.
- `test_cli_tasks_prompt_adherence_override_ab_and_guardrails` — Exercises all `app.cli.tasks` subcommands and asserts all 5 structured JSONL guardrail events (`retry_scheduled`, `timeout_fired`, `validation_quarantined`, `budget_exceeded`, `step_limit_exceeded`).

All 61 tests pass (`61 passed, 1 warning`) and `ruff check app tests` passes cleanly.
