import hashlib
import json
import time
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import CaseResult, EvaluationRun, ModelCallTrace, PromptVersion, TestCase
from app.eval.validators import evaluate_output, validate_case_definition
from app.observability import emit_event
from app.providers.base import ModelProvider, ProviderError


def estimate_tokens(text: str) -> int:
    # Conservative ~4 chars/token heuristic when provider tokenizer is unavailable
    return max(1, (len(text) + 3) // 4)


def snapshot_cases(cases: list[TestCase]) -> tuple[list[dict], str]:
    payload = [
        {
            "stable_key": c.stable_key,
            "kind": c.kind,
            "category": c.category,
            "input_text": c.input_text,
            "check_type": c.check_type,
            "check_config_json": c.check_config_json,
            "enabled": c.enabled,
        }
        for c in sorted(cases, key=lambda x: x.stable_key)
    ]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return payload, digest


def run_evaluation(
    db: Session,
    *,
    prompt_version: PromptVersion,
    cases: list[TestCase],
    provider: ModelProvider,
    kind: str,
    threshold: float = 0.90,
) -> EvaluationRun:
    for c in cases:
        validate_case_definition(c.check_type, c.check_config_json)

    snapshot, snapshot_hash = snapshot_cases(cases)
    enabled_cases = [c for c in snapshot if c["enabled"]]

    run = EvaluationRun(
        project_id=prompt_version.project_id,
        prompt_version_id=prompt_version.id,
        suite_snapshot_json=snapshot,
        suite_snapshot_hash=snapshot_hash,
        kind=kind,
        provider_name=provider.provider_name,
        model_name=provider.model_name,
        status="running",
        threshold=threshold,
        started_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    emit_event(
        "run_started",
        run_id=run.id,
        kind=kind,
        provider=provider.provider_name,
        model=provider.model_name,
        suite_snapshot_hash=snapshot_hash,
        enabled_cases=len(enabled_cases),
        threshold=threshold,
    )

    metrics = {
        "retry_count": 0,
        "validation_failures": 0,
        "budget_rejections": 0,
        "timeouts": 0,
        "step_limit_events": 0,
    }
    passed = 0
    failed = 0
    total_latency_ms = 0
    steps_used = 0

    for case in enabled_cases:
        case_res = CaseResult(
            run_id=run.id,
            case_key=case["stable_key"],
            category=case["category"],
            status="failed",
            validation_status="skipped",
        )
        db.add(case_res)
        db.flush()

        if steps_used >= settings.eval_step_limit:
            metrics["step_limit_events"] += 1
            case_res.assertion_details_json = {"reason": "step_limit_exceeded"}
            emit_event(
                "step_limit_exceeded",
                run_id=run.id,
                case_key=case["stable_key"],
                steps_used=steps_used,
                step_limit=settings.eval_step_limit,
                message=f"STOP: Step limit reached ({steps_used}/{settings.eval_step_limit})",
            )
            failed += 1
            continue

        est_tokens = estimate_tokens(prompt_version.prompt_text) + estimate_tokens(case["input_text"])
        if est_tokens > settings.eval_max_input_tokens:
            metrics["budget_rejections"] += 1
            case_res.assertion_details_json = {"reason": "budget_exceeded", "estimated_tokens": est_tokens}
            emit_event(
                "budget_exceeded",
                run_id=run.id,
                case_key=case["stable_key"],
                estimated_tokens=est_tokens,
                max_input_tokens=settings.eval_max_input_tokens,
                message="REJECT: Input exceeds token budget",
            )
            failed += 1
            continue

        response = None
        last_error: ProviderError | None = None
        case_start = time.monotonic()

        for attempt in range(1, settings.eval_max_retries + 2):
            steps_used += 1
            t0 = datetime.now(timezone.utc)
            mono0 = time.monotonic()
            try:
                response = provider.complete(
                    system_prompt=prompt_version.prompt_text,
                    user_input=case["input_text"],
                    timeout_s=settings.eval_timeout_seconds,
                )
                dur_ms = int((time.monotonic() - mono0) * 1000)
                db.add(
                    ModelCallTrace(
                        run_id=run.id,
                        case_result_id=case_res.id,
                        provider_name=provider.provider_name,
                        model_name=provider.model_name,
                        attempt=attempt,
                        started_at=t0,
                        finished_at=datetime.now(timezone.utc),
                        duration_ms=dur_ms,
                        outcome="success",
                        retry_decision="none",
                        prompt_tokens=response.prompt_tokens,
                        completion_tokens=response.completion_tokens,
                    )
                )
                emit_event(
                    "model_call",
                    run_id=run.id,
                    case_key=case["stable_key"],
                    attempt=attempt,
                    provider=provider.provider_name,
                    model=provider.model_name,
                    duration_ms=dur_ms,
                    outcome="success",
                    retry_decision="none",
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                )
                break
            except ProviderError as exc:
                dur_ms = int((time.monotonic() - mono0) * 1000)
                last_error = exc
                if exc.error_class == "timeout":
                    metrics["timeouts"] += 1
                    emit_event(
                        "timeout_fired",
                        run_id=run.id,
                        case_key=case["stable_key"],
                        attempt=attempt,
                        timeout_s=settings.eval_timeout_seconds,
                        duration_ms=dur_ms,
                        message=f"TIMEOUT: Provider call exceeded {settings.eval_timeout_seconds}s",
                    )
                should_retry = (
                    exc.transient
                    and attempt <= settings.eval_max_retries
                    and steps_used < settings.eval_step_limit
                )
                decision = "retry" if should_retry else "stop"
                db.add(
                    ModelCallTrace(
                        run_id=run.id,
                        case_result_id=case_res.id,
                        provider_name=provider.provider_name,
                        model_name=provider.model_name,
                        attempt=attempt,
                        started_at=t0,
                        finished_at=datetime.now(timezone.utc),
                        duration_ms=dur_ms,
                        outcome="error",
                        error_class=exc.error_class,
                        retry_decision=decision,
                    )
                )
                emit_event(
                    "model_call",
                    run_id=run.id,
                    case_key=case["stable_key"],
                    attempt=attempt,
                    provider=provider.provider_name,
                    model=provider.model_name,
                    duration_ms=dur_ms,
                    outcome="error",
                    error_class=exc.error_class,
                    retry_decision=decision,
                )
                if should_retry:
                    metrics["retry_count"] += 1
                    case_res.retry_count += 1
                    delay_s = settings.eval_retry_base_delay_s * (2 ** (attempt - 1))
                    emit_event(
                        "retry_scheduled",
                        run_id=run.id,
                        case_key=case["stable_key"],
                        attempt=attempt,
                        delay_s=delay_s,
                        error_class=exc.error_class,
                        message=f"RETRY: Backing off {delay_s}s after {exc.error_class}",
                    )
                    time.sleep(delay_s)
                else:
                    break

        case_res.latency_ms = int((time.monotonic() - case_start) * 1000)
        total_latency_ms += case_res.latency_ms

        if response is None:
            case_res.status = "error"
            case_res.assertion_details_json = {"error": last_error.error_class if last_error else "unknown"}
            failed += 1
            continue

        val = evaluate_output(response.content, case["check_type"], case["check_config_json"])
        case_res.validation_status = val.validation_status
        case_res.assertion_details_json = val.details
        case_res.prompt_tokens = response.prompt_tokens
        case_res.completion_tokens = response.completion_tokens
        case_res.safe_evidence_summary = (
            response.content[:240]
            if settings.retain_raw_evidence_text
            else f"len={len(response.content)} chars; status={val.validation_status}"
        )

        if val.passed:
            case_res.status = "passed"
            passed += 1
        else:
            case_res.status = "failed"
            metrics["validation_failures"] += 1
            emit_event(
                "validation_quarantined",
                run_id=run.id,
                case_key=case["stable_key"],
                check_type=case["check_type"],
                validation_status=val.validation_status,
                details=val.details,
                message=f"QUARANTINE: Case {case['stable_key']} failed {case['check_type']}",
            )
            failed += 1

    total = passed + failed
    run.total_cases = total
    run.passed_cases = passed
    run.failed_cases = failed
    run.pass_rate = round(passed / total, 4) if total else 0.0
    run.aggregate_latency_ms = total_latency_ms
    run.metrics_json = metrics
    run.status = "completed"
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    emit_event(
        "run_completed",
        run_id=run.id,
        kind=kind,
        total_cases=total,
        passed_cases=passed,
        failed_cases=failed,
        pass_rate=run.pass_rate,
        aggregate_latency_ms=total_latency_ms,
        metrics=metrics,
    )
    return run
