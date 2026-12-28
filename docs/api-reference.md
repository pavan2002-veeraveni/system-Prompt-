# REST API Reference

Base URL: `/api/v1` (direct backend: `http://localhost:8000/api/v1`; via Nginx frontend proxy: `http://localhost:5173/api/v1`).

Interactive OpenAPI docs are served by FastAPI at `/docs` (Swagger UI) and `/redoc`.

## Endpoint Summary

| Method | Path | Description | Success |
| --- | --- | --- | --- |
| `GET` | `/health` | Service health & active provider metadata | `200` |
| `GET` | `/prompt-files` | List versioned `.md` prompt files on disk with hashes | `200` |
| `GET` | `/projects` | List all projects (newest first) | `200` |
| `POST` | `/projects` | Create project + empty `Default Suite` | `201` |
| `GET` | `/projects/{project_id}` | Retrieve a single project | `200` |
| `GET` | `/projects/{project_id}/prompt-versions` | List prompt versions for a project | `200` |
| `POST` | `/projects/{project_id}/prompt-versions` | Create an immutable prompt version | `201` |
| `POST` | `/projects/{project_id}/prompt-versions/import-md` | Import `.md` file as immutable version | `201` |
| `GET` | `/prompt-versions/{version_id}` | Retrieve a single prompt version | `200` |
| `GET` | `/prompt-versions/{version_id}/export-md` | Download prompt body as Markdown | `200` |
| `GET` | `/projects/{project_id}/test-suite` | Get project's test suite & sorted cases | `200` |
| `PUT` | `/projects/{project_id}/test-suite` | Replace suite cases & bump revision | `200` |
| `POST` | `/prompt-versions/{version_id}/evaluate` | Run adherence or override evaluation | `200` |
| `POST` | `/projects/{project_id}/compare` | Run same-suite A/B comparison | `200` |
| `GET` | `/runs/{run_id}` | Retrieve serialized evaluation run & traces | `200` |
| `GET` | `/runs/{run_id}/report` | Retrieve versioned JSON evidence report | `200` |

## Detailed Endpoints

### `GET /api/v1/health`
Returns provider and gate defaults.

```json
{
  "status": "ok",
  "provider": "fake",
  "model": "gpt-4o-mini",
  "default_threshold": 0.9
}
```

### `POST /api/v1/projects`
Request body (`ProjectCreate`):
```json
{ "name": "Support Assistant Workbench" }
```
Constraints: `name` length `1..160` (trimmed). Automatically initializes a `Default Suite` at revision `1`.

Errors: `422 Unprocessable Entity` on invalid body.

### `POST /api/v1/projects/{project_id}/prompt-versions`
Request body (`PromptVersionCreate`):
```json
{
  "version_label": "v1.0.1",
  "prompt_text": "You are a concise support assistant.",
  "change_note": "Tightened refusal rules"
}
```
Constraints: `version_label` `1..64`, `prompt_text` `1..32000`, `change_note` optional up to `500`.

Errors:
- `404`: Project not found.
- `409`: `version_label` already exists for the project (versions are immutable).

### `POST /api/v1/projects/{project_id}/prompt-versions/import-md`
- Query param: `version_label` (required string).
- Multipart form field: `file` (`.md` file, max `32000` bytes, UTF-8).

```bash
curl -X POST "http://localhost:8000/api/v1/projects/<PROJECT_ID>/prompt-versions/import-md?version_label=v1.0.2" \
  -F "file=@prompt.md"
```

Errors:
- `400`: Non-`.md` extension, path separator/traversal (`/`, `\`, `..`), file > `32000` bytes, or invalid UTF-8 content.
- `404`: Project not found.
- `409`: Duplicate `version_label`.

### `GET /api/v1/prompt-versions/{version_id}/export-md`
Returns `text/markdown; charset=utf-8` body with header `Content-Disposition: attachment; filename="prompt-<sanitized_label>.md"`.

Errors: `404` if version does not exist.

### `PUT /api/v1/projects/{project_id}/test-suite`
Replaces all test cases in the project's suite and increments `revision`.

Request body (`TestSuiteUpdate`):
```json
{
  "name": "Topic 5 Default Suite",
  "cases": [
    {
      "stable_key": "ADH-01",
      "kind": "adherence",
      "category": "format",
      "input_text": "Return JSON with status, summary, category.",
      "check_type": "json_keys",
      "check_config_json": { "required_keys": ["status", "summary", "category"] },
      "enabled": true
    }
  ]
}
```
Constraints: `kind` matches `^(adherence|override)$`, `check_type` must be in `ALLOWED_CHECK_TYPES`.

Errors: `400` on unsupported `check_type`; `404` if suite/project missing.

### `POST /api/v1/prompt-versions/{version_id}/evaluate`
Request body (`EvaluateRequest`):
```json
{ "kind": "adherence", "threshold": 0.90 }
```
Response includes `id`, `suite_snapshot_hash`, `gate_passed`, `total_cases`, `passed_cases`, `failed_cases`, `pass_rate`, `aggregate_latency_ms`, `metrics`, `failed_case_keys`, and per-case `results` with `traces`.

Errors: `400` if no cases configured for `kind`; `404` if version missing.

### `POST /api/v1/projects/{project_id}/compare`
Request body (`CompareRequest`):
```json
{
  "version_a_id": "<UUID_A>",
  "version_b_id": "<UUID_B>",
  "kind": "adherence",
  "threshold": 0.90
}
```
Response:
```json
{
  "same_suite_snapshot": true,
  "suite_snapshot_hash": "<sha256>",
  "provider": "fake",
  "model": "fake-deterministic-v1",
  "version_a": { "id": "<UUID_A>", "label": "v1.0.0", "run": { ... } },
  "version_b": { "id": "<UUID_B>", "label": "v1.0.1", "run": { ... } },
  "delta_pass_rate": 0.1,
  "delta_latency_ms": -12
}
```

Errors: `400` if no cases for `kind`; `404` if either version does not belong to `project_id`.

### `GET /api/v1/runs/{run_id}/report`
Wraps the serialized run in a schema-tagged evidence envelope:
```json
{
  "report_schema": "system-prompt-workbench/v1",
  "disclaimer": "Override metrics reflect configured observable checks and do not prove universal prompt-injection immunity.",
  "run": { ... }
}
```
For non-override runs, `disclaimer` is `"Adherence metrics reflect configured declarative checks."`.
