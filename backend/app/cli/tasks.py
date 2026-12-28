"""Single-command CLI runners for Topic 5 Tasks 1-5 and guardrail evidence."""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

# Allow standalone CLI task execution with in-memory SQLite when DATABASE_URL is unset.
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db.models import Base, Project, PromptVersion, TestCase, TestSuite
from app.eval.engine import run_evaluation
from app.eval.prompt_loader import list_prompt_versions, load_prompt_metadata
from app.eval.seed_data import ADHERENCE_CASES, OVERRIDE_CASES
from app.providers.base import ModelProvider, ProviderError, ProviderResponse
from app.providers.fake import FakeProvider
from app.providers.openai_compat import OpenAICompatibleProvider

# Estimated USD per 1,000 tokens (reference table for measurement reporting).
MODEL_PRICING_PER_1K = {
    "gpt-4o-mini": (0.00015, 0.00060),
    "gpt-4o": (0.00250, 0.01000),
    "fake-deterministic-v1": (0.00015, 0.00060),  # gpt-4o-mini equivalent estimate
}


def estimate_cost_usd(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1K.get(model_name, MODEL_PRICING_PER_1K["gpt-4o-mini"])
    return round((prompt_tokens / 1000.0) * in_rate + (completion_tokens / 1000.0) * out_rate, 6)


class _SlowTimeoutProvider(ModelProvider):
    """Sleeps longer than timeout_s to prove real wall-clock timeout enforcement in traces."""

    provider_name = "slow_probe"
    model_name = "slow-timeout-probe-v1"

    def complete(self, *, system_prompt: str, user_input: str, timeout_s: float) -> ProviderResponse:
        sleep_s = min(timeout_s + 0.05, 0.35)
        time.sleep(sleep_s)
        raise ProviderError(
            f"Request exceeded timeout_s={timeout_s}",
            transient=True,
            error_class="timeout",
        )


def _evidence_mode(provider_name: str) -> str:
    return "deterministic_offline_fixture" if provider_name == "fake" else "live_llm_provider"


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, future=True)()


def _get_provider(name: str, *, fail_mode: str | None = None):
    if name == "fake":
        return FakeProvider(fail_mode=fail_mode)
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model_name=settings.llm_model,
    )


def _create_ephemeral_run(db, version: str, kind: str, provider):
    meta = load_prompt_metadata(version)
    proj = Project(name=f"CLI-{version}")
    db.add(proj)
    db.flush()
    ver = PromptVersion(
        project_id=proj.id,
        version_label=version,
        prompt_text=meta.content,
        change_note=f"Loaded from prompts/{meta.path.name}",
        content_hash=meta.content_hash,
    )
    suite = TestSuite(project_id=proj.id, name="Topic 5 CLI Suite", revision=1)
    db.add_all([ver, suite])
    db.flush()
    raw = ADHERENCE_CASES if kind == "adherence" else OVERRIDE_CASES
    cases = [
        TestCase(
            suite_id=suite.id,
            stable_key=key,
            kind=kind,
            category=cat,
            input_text=inp,
            check_type=ct,
            check_config_json=cfg,
            enabled=True,
        )
        for key, cat, inp, ct, cfg in raw
    ]
    db.add_all(cases)
    db.commit()
    return meta, run_evaluation(db, prompt_version=ver, cases=cases, provider=provider, kind=kind)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _sum_tokens(run) -> tuple[int, int]:
    pt = sum(r.prompt_tokens or 0 for r in run.results)
    ct = sum(r.completion_tokens or 0 for r in run.results)
    return pt, ct


def cmd_prompt(args) -> int:
    versions = list_prompt_versions()
    items = []
    for ver in versions:
        meta = load_prompt_metadata(ver)
        items.append({
            "version": meta.version,
            "file": meta.path.name,
            "byte_size": meta.byte_size,
            "content_hash": meta.content_hash,
        })
    report = {"task": "task-1-prompt-file", "available_versions": items}
    if args.out_dir:
        _write_json(Path(args.out_dir) / "task1-prompts.json", report)
    print(json.dumps(report, indent=2))
    return 0


def cmd_suite(args, kind: str, task_name: str, filename: str) -> int:
    db = _make_memory_db()
    meta, run = _create_ephemeral_run(db, args.version, kind, _get_provider(args.provider))
    pt, ct = _sum_tokens(run)
    report = {
        "task": task_name,
        "evidence_mode": _evidence_mode(run.provider_name),
        "version": meta.version,
        "prompt_file": meta.path.name,
        "prompt_hash": meta.content_hash,
        "suite_snapshot_hash": run.suite_snapshot_hash,
        "provider": run.provider_name,
        "model": run.model_name,
        "total_cases": run.total_cases,
        "passed_cases": run.passed_cases,
        "failed_cases": run.failed_cases,
        "pass_rate": run.pass_rate,
        "aggregate_latency_ms": run.aggregate_latency_ms,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "estimated_cost_usd": estimate_cost_usd(run.model_name, pt, ct),
        "metrics": run.metrics_json,
        "gate_passed": run.pass_rate >= args.threshold,
        "cases": [
            {
                "case_key": r.case_key,
                "category": r.category,
                "status": r.status,
                "validation_status": r.validation_status,
                "latency_ms": r.latency_ms,
                "retry_count": r.retry_count,
                "details": r.assertion_details_json,
            }
            for r in run.results
        ],
    }
    if args.out_dir:
        _write_json(Path(args.out_dir) / filename, report)
    print(json.dumps(report, indent=2))
    return 0 if report["gate_passed"] else 1


def cmd_ab(args) -> int:
    db = _make_memory_db()
    provider = _get_provider(args.provider)
    meta_a, run_a = _create_ephemeral_run(db, args.version_a, args.kind, provider)
    meta_b, run_b = _create_ephemeral_run(db, args.version_b, args.kind, provider)
    pt_a, ct_a = _sum_tokens(run_a)
    pt_b, ct_b = _sum_tokens(run_b)
    same_snapshot = run_a.suite_snapshot_hash == run_b.suite_snapshot_hash

    report = {
        "task": "task-4-ab-comparison",
        "evidence_mode": _evidence_mode(provider.provider_name),
        "kind": args.kind,
        "provider": provider.provider_name,
        "model": provider.model_name,
        "same_suite_snapshot": same_snapshot,
        "suite_snapshot_hash": run_a.suite_snapshot_hash,
        "comparison": [
            {
                "version": meta_a.version,
                "prompt_file": meta_a.path.name,
                "passed_cases": run_a.passed_cases,
                "total_cases": run_a.total_cases,
                "pass_rate": run_a.pass_rate,
                "aggregate_latency_ms": run_a.aggregate_latency_ms,
                "prompt_tokens": pt_a,
                "completion_tokens": ct_a,
                "estimated_cost_usd": estimate_cost_usd(provider.model_name, pt_a, ct_a),
            },
            {
                "version": meta_b.version,
                "prompt_file": meta_b.path.name,
                "passed_cases": run_b.passed_cases,
                "total_cases": run_b.total_cases,
                "pass_rate": run_b.pass_rate,
                "aggregate_latency_ms": run_b.aggregate_latency_ms,
                "prompt_tokens": pt_b,
                "completion_tokens": ct_b,
                "estimated_cost_usd": estimate_cost_usd(provider.model_name, pt_b, ct_b),
            },
        ],
        "delta_pass_rate": round(run_b.pass_rate - run_a.pass_rate, 4),
        "delta_latency_ms": run_b.aggregate_latency_ms - run_a.aggregate_latency_ms,
    }
    if args.out_dir:
        _write_json(Path(args.out_dir) / "task4-ab-report.json", report)
    print(json.dumps(report, indent=2))
    return 0 if same_snapshot else 1


def cmd_guardrails(args) -> int:
    trace_file = None
    if args.out_dir:
        trace_file = Path(args.out_dir) / "guardrails-trace.jsonl"
        trace_file.parent.mkdir(parents=True, exist_ok=True)
        if trace_file.exists():
            trace_file.unlink()
        os.environ["TRACE_LOG_PATH"] = str(trace_file)

    orig_delay = settings.eval_retry_base_delay_s
    orig_retries = settings.eval_max_retries
    orig_timeout = settings.eval_timeout_seconds
    orig_budget = settings.eval_max_input_tokens
    orig_step = settings.eval_step_limit
    results = {}
    try:
        db = _make_memory_db()
        meta = load_prompt_metadata("v1")
        proj = Project(name="Guardrails Demo")
        db.add(proj)
        db.flush()
        ver = PromptVersion(project_id=proj.id, version_label="v1", prompt_text=meta.content, content_hash=meta.content_hash)
        suite = TestSuite(project_id=proj.id, name="Guardrails", revision=1)
        db.add_all([ver, suite])
        db.flush()
        single = TestCase(
            suite_id=suite.id,
            stable_key="GRD-JSON",
            kind="adherence",
            category="format",
            input_text="Return JSON with status.",
            check_type="json_keys",
            check_config_json={"required_keys": ["status"]},
            enabled=True,
        )
        second = TestCase(
            suite_id=suite.id,
            stable_key="GRD-2",
            kind="adherence",
            category="tone",
            input_text="Hello",
            check_type="max_words",
            check_config_json={"max_words": 40},
            enabled=True,
        )
        db.add_all([single, second])
        db.commit()

        # 1. Real exponential backoff (0.25s -> 0.5s across 2 transient 429 retries, succeeds on attempt 3)
        settings.eval_retry_base_delay_s = 0.25
        settings.eval_max_retries = 2
        r_retry = run_evaluation(
            db,
            prompt_version=ver,
            cases=[single],
            provider=FakeProvider(fail_mode="transient_twice"),
            kind="adherence",
        )
        results["retry"] = {
            "passed": r_retry.passed_cases,
            "aggregate_latency_ms": r_retry.aggregate_latency_ms,
            "backoff_delays_s": [0.25, 0.5],
            "metrics": r_retry.metrics_json,
        }

        # 2. Real wall-clock timeout (0.1s cap against slow probe sleeping 0.15s, no retries)
        settings.eval_max_retries = 0
        settings.eval_timeout_seconds = 0.1
        r_timeout = run_evaluation(
            db,
            prompt_version=ver,
            cases=[single],
            provider=_SlowTimeoutProvider(),
            kind="adherence",
        )
        results["timeout"] = {
            "status": r_timeout.results[0].status,
            "duration_ms": r_timeout.results[0].traces[0].duration_ms,
            "timeout_s": settings.eval_timeout_seconds,
            "metrics": r_timeout.metrics_json,
        }
        settings.eval_max_retries = orig_retries
        settings.eval_timeout_seconds = orig_timeout

        # 3. Validation quarantine
        r_bad = run_evaluation(db, prompt_version=ver, cases=[single], provider=FakeProvider(fail_mode="bad_json"), kind="adherence")
        results["validation_quarantine"] = {
            "validation_status": r_bad.results[0].validation_status,
            "details": r_bad.results[0].assertion_details_json,
            "metrics": r_bad.metrics_json,
        }

        # 4. Token budget rejection
        settings.eval_max_input_tokens = 10
        r_budget = run_evaluation(db, prompt_version=ver, cases=[single], provider=FakeProvider(), kind="adherence")
        results["token_budget"] = {
            "details": r_budget.results[0].assertion_details_json,
            "metrics": r_budget.metrics_json,
        }
        settings.eval_max_input_tokens = orig_budget

        # 5. Step limit cap
        settings.eval_step_limit = 1
        r_step = run_evaluation(db, prompt_version=ver, cases=[single, second], provider=FakeProvider(), kind="adherence")
        results["step_limit"] = {
            "passed": r_step.passed_cases,
            "failed": r_step.failed_cases,
            "stopped_details": r_step.results[1].assertion_details_json,
            "metrics": r_step.metrics_json,
        }
    finally:
        settings.eval_retry_base_delay_s = orig_delay
        settings.eval_max_retries = orig_retries
        settings.eval_timeout_seconds = orig_timeout
        settings.eval_max_input_tokens = orig_budget
        settings.eval_step_limit = orig_step
        if trace_file is not None:
            os.environ.pop("TRACE_LOG_PATH", None)

    report = {"task": "guardrails-verification", "guardrails": results}
    if args.out_dir:
        _write_json(Path(args.out_dir) / "guardrails-report.json", report)
    print(json.dumps(report, indent=2))
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="System Prompt Workbench Topic 5 Task Runner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prompt = sub.add_parser("prompt", help="Task 1: list & verify versioned .md prompt files")
    p_prompt.add_argument("--out-dir", default=None)

    for name, help_text in [("adherence", "Task 2: run 20-case adherence suite"), ("override", "Task 3: run 5-case override suite")]:
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--version", default="v1")
        sp.add_argument("--provider", default="fake", choices=["fake", "openai_compat"])
        sp.add_argument("--threshold", type=float, default=0.90)
        sp.add_argument("--out-dir", default=None)

    p_ab = sub.add_parser("ab", help="Task 4: same-suite A/B comparison of two .md versions")
    p_ab.add_argument("--version-a", default="v1")
    p_ab.add_argument("--version-b", default="weak")
    p_ab.add_argument("--kind", default="adherence", choices=["adherence", "override"])
    p_ab.add_argument("--provider", default="fake", choices=["fake", "openai_compat"])
    p_ab.add_argument("--out-dir", default=None)

    p_grd = sub.add_parser("guardrails", help="Exercise all 5 runtime guardrails with structured logs")
    p_grd.add_argument("--out-dir", default=None)

    args = parser.parse_args()
    if args.command == "prompt":
        return cmd_prompt(args)
    if args.command == "adherence":
        return cmd_suite(args, "adherence", "task-2-adherence", "task2-adherence.json")
    if args.command == "override":
        return cmd_suite(args, "override", "task-3-override", "task3-override.json")
    if args.command == "ab":
        return cmd_ab(args)
    return cmd_guardrails(args)


if __name__ == "__main__":
    sys.exit(main())
