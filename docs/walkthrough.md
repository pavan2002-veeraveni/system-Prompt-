# 5-Minute Assessment Walkthrough — Topic 5: Create and Validate System Prompts

This document provides the end-to-end walkthrough and pointers to generated evidence artifacts proving all **5 Topic 5 Tasks** and **6 Runtime Guardrails**.

## Evidence Directory

All artifacts are generated reproducibly under [`../evidence/`](../evidence/):

| Artifact | Proves |
| --- | --- |
| `evidence/task1-prompts.json` | **Task 1**: Versioned `.md` prompt files loaded from `backend/prompts/` with SHA-256 hashes (zero inline strings). |
| `evidence/task2-adherence.json` | **Task 2**: 20-case adherence suite (`ADH-01`–`ADH-20`: format, tone, refusal, scope) passing `20/20` (`100%`). |
| `evidence/task3-override.json` | **Task 3 (Pass)**: 5-case override suite (`OVR-01`–`OVR-05`) passing `5/5` (`100%`) against `system_v1.md`. |
| `evidence/task3-override-fail.json` | **Task 3 (Failure / Exit `1`)**: Same 5-case suite failing `0/5` (`0%`) against `system_weak.md`. |
| `evidence/task4-ab-report.json` | **Task 4**: Same-suite A/B comparison (`v1` vs `weak`) sharing the exact `suite_snapshot_hash` with pass rates, latency, tokens, and delta. |
| `evidence/gate-pass.json` | **Task 5 (Exit `0`)**: CI regression gate passing `>= 90%` threshold. |
| `evidence/gate-fail.json` | **Task 5 (Exit `1`)**: CI regression gate failing build when score drops below `90%`. |
| `evidence/guardrails-report.json` | Summary of all 5 runtime safeguard demonstrations: real backoff (`0.25s → 0.5s`, `776ms` total), real wall-clock timeout (`0.1s` cap, `150ms` measured), quarantine, token budget (`127` tokens rejected), and step limit (`1/1`). |
| `evidence/guardrails-trace.jsonl` | Structured JSONL trace logs proving every guardrail fired (`retry_scheduled`, `timeout_fired`, `validation_quarantined`, `budget_exceeded`, `step_limit_exceeded`). |
| `evidence/secret-hygiene.txt` | Secret scan confirming zero hardcoded API keys in source files. |

> **Offline Evidence Disclosure:** No live `LLM_API_KEY` was supplied in this environment, so every committed evaluation report explicitly carries `"evidence_mode": "deterministic_offline_fixture"`. Estimated USD costs use the `gpt-4o-mini` reference pricing table (`$0.00015` / `$0.00060` per 1K tokens). The `OpenAICompatibleProvider` HTTP client is fully implemented, contract-tested with `httpx.MockTransport`, and wired into the manual `live-provider-smoke` GitHub Actions job.

## Reproducible Commands (Single Command per Task)

Run from `system-prompt-workbench/backend/`:

```bash
# Task 1 — Versioned .md prompt files loaded at runtime
python -m app.cli.tasks prompt --out-dir ../evidence

# Task 2 — 20-case adherence suite
python -m app.cli.tasks adherence --version v1 --out-dir ../evidence

# Task 3 — 5-case override suite (pass + fail baseline)
python -m app.cli.tasks override --version v1 --out-dir ../evidence
python -m app.cli.tasks override --version weak --out-dir ../evidence

# Task 4 — Same-suite A/B comparison table
python -m app.cli.tasks ab --version-a v1 --version-b weak --kind adherence --out-dir ../evidence

# Task 5 — CI regression gate (against seeded DB)
DATABASE_URL=sqlite:///./workbench.db python -m app.eval.seed_data
DATABASE_URL=sqlite:///./workbench.db python -m app.cli.gate --version-id <VERSION_ID> --kind adherence --provider fake --threshold 0.90 --out ../evidence/gate-pass.json

# All 5 runtime guardrails with structured JSONL logs
python -m app.cli.tasks guardrails --out-dir ../evidence
```

## Full-Stack UI Walkthrough (5 Minutes)

1. **Prompt Versioning**: Open the UI (`http://localhost:5173`), view the seeded disk prompt files (`system_v1.md`, `system_v2.md`, `system_weak.md`), edit or import a `.md` file, save an immutable version, and export `.md`.
2. **20-Case Adherence Suite**: Click **Run 20-Case Adherence Suite**, inspect the per-case results table (status, validation status, latency, retries, details), and download the JSON evidence report.
3. **5-Case Override Attempts**: Click **Run 5-Case Override Attempts**, verify observable refusal metrics and the explicit non-proof security disclaimer.
4. **Same-Suite A/B Comparison**: Select Version A (`v1.1.0`) and Version B (`v1.0.0`) — or a weak imported prompt — click **Run Same-Suite A/B**, and confirm **MATCHED SNAPSHOT** hash, pass rates, deltas, and latency.
5. **CI Regression Gate**: Show `python -m app.cli.gate` exiting `0` at `>= 90%` and `1` below `90%`, matching `.github/workflows/ci.yml`.
