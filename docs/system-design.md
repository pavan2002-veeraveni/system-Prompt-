# System Design

## 1. High-Level Architecture

System Prompt Workbench separates authoring, deterministic evaluation, provider communication, persistence, and CI regression gating into decoupled components.

```mermaid
flowchart LR
    User["Engineer / Reviewer"] --> FE["Frontend SPA (React + Vite / Nginx)"]
    FE -->|"/api/v1/*"| API["Backend API (FastAPI)"]
    CI["GitHub Actions CI/CD"] --> CLI["Regression Gate CLI (app.cli.gate)"]
    API --> EVAL["Evaluation Engine (app.eval.engine)"]
    CLI --> EVAL
    EVAL --> VAL["Validators (app.eval.validators)"]
    EVAL --> PROV["ModelProvider Adapter"]
    PROV --> FAKE["FakeProvider (Offline / CI)"]
    PROV --> OAI["OpenAICompatibleProvider (HTTP)"]
    API --> DB[("PostgreSQL 16 (SQLite in unit tests)")]
    EVAL --> DB
    CLI --> DB
```

In production Docker Compose, the Nginx frontend container serves static SPA assets on port `80` (mapped to host `5173`) and reverse-proxies `/api/` to `http://backend:8000/api/`, keeping browser traffic same-origin and avoiding CORS configuration drift.

## 2. Data Model (ER Diagram)

All 7 tables are defined in `backend/app/db/models.py` and created by `backend/alembic/versions/0001_initial.py`. Primary keys are UUID v4 strings (`VARCHAR(36)`).

```mermaid
erDiagram
    projects ||--o{ prompt_versions : has
    projects ||--o{ test_suites : has
    projects ||--o{ evaluation_runs : tracks
    test_suites ||--o{ test_cases : contains
    prompt_versions ||--o{ evaluation_runs : evaluated_by
    evaluation_runs ||--o{ case_results : records
    evaluation_runs ||--o{ model_call_traces : logs
    case_results ||--o{ model_call_traces : attempts

    projects {
        string id PK
        string name
        datetime created_at
        datetime updated_at
    }
    prompt_versions {
        string id PK
        string project_id FK
        string version_label UK
        text prompt_text
        string change_note
        string content_hash
        datetime created_at
    }
    test_suites {
        string id PK
        string project_id FK
        string name
        int revision
        datetime created_at
    }
    test_cases {
        string id PK
        string suite_id FK
        string stable_key UK
        string kind
        string category
        text input_text
        string check_type
        json check_config_json
        bool enabled
        datetime created_at
        datetime updated_at
    }
    evaluation_runs {
        string id PK
        string project_id FK
        string prompt_version_id FK
        json suite_snapshot_json
        string suite_snapshot_hash
        string kind
        string provider_name
        string model_name
        string status
        float threshold
        int total_cases
        int passed_cases
        int failed_cases
        float pass_rate
        int aggregate_latency_ms
        json metrics_json
        datetime started_at
        datetime finished_at
    }
    case_results {
        string id PK
        string run_id FK
        string case_key
        string category
        string status
        string validation_status
        json assertion_details_json
        int latency_ms
        int retry_count
        int prompt_tokens
        int completion_tokens
        string safe_evidence_summary
    }
    model_call_traces {
        string id PK
        string run_id FK
        string case_result_id FK
        string provider_name
        string model_name
        int attempt
        datetime started_at
        datetime finished_at
        int duration_ms
        string outcome
        string error_class
        string retry_decision
        int prompt_tokens
        int completion_tokens
    }
```

### Key Integrity Constraints

- `uq_project_version_label` on `prompt_versions(project_id, version_label)` enforces immutable version labels per project.
- `uq_suite_case_key` on `test_cases(suite_id, stable_key)` guarantees unique case identifiers within a suite.
- `ix_prompt_versions_project` and `ix_eval_runs_project` optimize per-project lookups.
- `ON DELETE CASCADE` on project/suite/run/case_result child links prevents orphaned rows. Note `evaluation_runs.prompt_version_id` does not cascade so historical run provenance cannot be silently lost.

## 3. Evaluation Execution Flow

```mermaid
sequenceDiagram
    participant Caller as API / CLI Gate
    participant Engine as run_evaluation()
    participant Val as validators.py
    participant Prov as ModelProvider
    participant DB as Database

    Caller->>Engine: prompt_version, cases, provider, kind, threshold
    Engine->>Val: validate_case_definition() for all cases
    Engine->>Engine: snapshot_cases() -> sorted JSON + SHA-256 hash
    Engine->>DB: INSERT evaluation_runs (status="running")
    loop For each enabled case
        Engine->>DB: INSERT case_results (status="failed", validation_status="skipped")
        alt steps_used >= eval_step_limit
            Engine->>Engine: record step_limit_events, mark failed
        else estimated_tokens > eval_max_input_tokens
            Engine->>Engine: record budget_rejections, mark failed
        else within limits
            loop attempt 1 .. eval_max_retries + 1
                Engine->>Prov: complete(system_prompt, user_input, timeout_s)
                alt success
                    Engine->>DB: INSERT model_call_traces (outcome="success", retry_decision="none")
                else ProviderError
                    Engine->>DB: INSERT model_call_traces (outcome="error", retry_decision="retry"|"stop")
                    Note over Engine: exponential backoff if transient & retries/steps remain
                end
            end
            alt response is None
                Engine->>Engine: case status="error"
            else response received
                Engine->>Val: evaluate_output(content, check_type, config)
                Engine->>Engine: persist status ("passed"/"failed"), validation_status ("valid"/"quarantined"), safe_evidence_summary
            end
        end
    end
    Engine->>DB: UPDATE evaluation_runs (totals, pass_rate, metrics_json, status="completed")
    Engine-->>Caller: EvaluationRun
```

## 4. Key Architectural Properties

### Immutable Prompt Versioning
Every saved prompt version computes `sha256(prompt_text.encode("utf-8"))` as `content_hash`. There are no `PUT`/`PATCH`/`DELETE` endpoints for `prompt_versions`; reusing a `version_label` in the same project returns `409 Conflict`.

### Deterministic Suite Snapshotting & Fair A/B Comparison
`snapshot_cases()` sorts cases by `stable_key`, serializes them with `json.dumps(..., sort_keys=True)`, and stores both the full JSON snapshot and its SHA-256 digest on every `EvaluationRun`.
- Disabled cases are **retained in the snapshot** for auditability but **skipped during execution**.
- In `POST /api/v1/projects/{project_id}/compare`, both versions run against the same case list and provider instance, returning `same_suite_snapshot`, `suite_snapshot_hash`, `delta_pass_rate`, and `delta_latency_ms`.

### Runtime Safeguards

| Safeguard | Setting | Default | Behavior |
| --- | --- | --- | --- |
| Global step cap | `EVAL_STEP_LIMIT` | `50` | Stops issuing provider calls once total attempts across a run reach limit; increments `metrics.step_limit_events`. |
| Per-call timeout | `EVAL_TIMEOUT_SECONDS` | `15.0` | Passed to `httpx.Client(timeout=...)`; timeouts are classified as transient and increment `metrics.timeouts`. |
| Bounded retries | `EVAL_MAX_RETRIES` | `3` | Retries only when `ProviderError.transient=True`, attempts remain, and `steps_used < eval_step_limit`. |
| Exponential backoff | `EVAL_RETRY_BASE_DELAY_S` | `0.5` | Sleeps `base * 2^(attempt - 1)` seconds between retries. |
| Input token budget | `EVAL_MAX_INPUT_TOKENS` | `4096` | Uses conservative `(len(text) + 3) // 4` heuristic on `prompt + user_input`; oversized cases fail with `budget_exceeded` without calling the provider. |
| Regression threshold | `EVAL_DEFAULT_THRESHOLD` | `0.90` | Pass rate `< threshold` marks `gate_passed=false` in API and exits `1` in CLI gate. |

### Security & Privacy Model
- **Path-traversal protection on `.md` import**: Rejects filenames not ending in `.md` or containing `/`, `\`, or `..`. Enforces a `32000`-byte maximum upload size.
- **Header-safe `.md` export**: Sanitizes `version_label` with `re.sub(r"[^A-Za-z0-9._-]", "_", label)` before building `Content-Disposition`.
- **Secret redaction**: `redact_secrets()` replaces any occurrence of `LLM_API_KEY` in `httpx.RequestError` messages with `[REDACTED]` before raising `ProviderError`.
- **Safe evidence retention**: By default (`RETAIN_RAW_EVIDENCE_TEXT=false`), `case_results.safe_evidence_summary` stores only `len=<N> chars; status=<valid|quarantined>` rather than raw model output.
- **Honest security disclaimer**: Override reports explicitly state that metrics reflect configured observable checks and do not prove universal prompt-injection immunity.
- **Non-root container execution**: Backend runtime container runs as UID `10001` (`appuser`) with a minimal copied virtual environment.

## 5. Known Trade-offs & Future Considerations

- **Synchronous evaluation execution**: Runs execute inline inside the HTTP request lifecycle. For very large suites or slow LLM providers, moving execution to a background worker queue (with polling on `GET /api/v1/runs/{run_id}`) is recommended.
- **Heuristic token estimation**: `estimate_tokens()` uses a 4 chars/token approximation to avoid mandatory tokenizer dependencies across arbitrary OpenAI-compatible models.
- **Single suite per project**: Routes currently query `.filter_by(project_id=...).first()`. Multi-suite selection can be added by exposing `suite_id` in evaluation/compare payloads.
- **Authentication & multi-tenancy**: Not currently built in; deploy behind an API gateway or add auth middleware for shared/external environments.
