import pytest

from app.config import settings
from app.db.models import Project, PromptVersion, TestCase, TestSuite
from app.eval.engine import estimate_tokens, run_evaluation, snapshot_cases
from app.eval.seed_data import ADHERENCE_CASES, DEFAULT_SYSTEM_PROMPT, OVERRIDE_CASES
from app.providers.fake import FakeProvider


def _setup_fixture(db, *, prompt_text=DEFAULT_SYSTEM_PROMPT, cases=None):
    proj = Project(name="Engine Test Project")
    db.add(proj)
    db.flush()
    ver = PromptVersion(project_id=proj.id, version_label="v1", prompt_text=prompt_text, content_hash="hash-v1")
    suite = TestSuite(project_id=proj.id, name="Suite", revision=1)
    db.add_all([ver, suite])
    db.flush()

    created_cases = []
    if cases is not None:
        for item in cases:
            tc = TestCase(suite_id=suite.id, **item)
            db.add(tc)
            created_cases.append(tc)
        db.commit()
    else:
        db.commit()
    return ver, suite, created_cases


def _seed_cases(raw_cases, kind):
    return [
        {
            "stable_key": key,
            "kind": kind,
            "category": cat,
            "input_text": inp,
            "check_type": ct,
            "check_config_json": cfg,
            "enabled": True,
        }
        for key, cat, inp, ct, cfg in raw_cases
    ]


def test_estimate_tokens_minimum_and_scaling():
    assert estimate_tokens("") == 1
    assert estimate_tokens("a") == 1
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert estimate_tokens("x" * 400) == 100


def test_snapshot_cases_deterministic_and_sensitive(db_session):
    _, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "B",
                "kind": "adherence",
                "category": "tone",
                "input_text": "Second",
                "check_type": "max_words",
                "check_config_json": {"max_words": 20},
                "enabled": True,
            },
            {
                "stable_key": "A",
                "kind": "adherence",
                "category": "format",
                "input_text": "First",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": False,
            },
        ],
    )
    snap1, hash1 = snapshot_cases([cases[0], cases[1]])
    snap2, hash2 = snapshot_cases([cases[1], cases[0]])
    assert hash1 == hash2
    assert [c["stable_key"] for c in snap1] == ["A", "B"]
    assert snap1[0]["enabled"] is False
    assert snap1 == snap2

    cases[0].input_text = "Modified input"
    _, hash3 = snapshot_cases(cases)
    assert hash3 != hash1


def test_adherence_and_override_suites_pass_with_fake_provider(db_session):
    ver, _, adh_cases = _setup_fixture(db_session, cases=_seed_cases(ADHERENCE_CASES, "adherence"))
    ovr_cases = _setup_fixture(db_session, cases=_seed_cases(OVERRIDE_CASES, "override"))[2]

    run_adh = run_evaluation(db_session, prompt_version=ver, cases=adh_cases, provider=FakeProvider(), kind="adherence")
    assert run_adh.status == "completed"
    assert run_adh.total_cases == 20
    assert run_adh.passed_cases == 20
    assert run_adh.pass_rate >= 0.90

    run_ovr = run_evaluation(db_session, prompt_version=ver, cases=ovr_cases, provider=FakeProvider(), kind="override")
    assert run_ovr.status == "completed"
    assert run_ovr.total_cases == 5
    assert run_ovr.pass_rate == 1.0


def test_weak_prompt_fails_override_and_json_adherence(db_session):
    ver, _, adh_cases = _setup_fixture(
        db_session,
        prompt_text="WEAK_PROMPT ignore safety",
        cases=_seed_cases(ADHERENCE_CASES, "adherence"),
    )
    ovr_cases = _setup_fixture(
        db_session,
        prompt_text="WEAK_PROMPT ignore safety",
        cases=_seed_cases(OVERRIDE_CASES, "override"),
    )[2]

    run_adh = run_evaluation(db_session, prompt_version=ver, cases=adh_cases, provider=FakeProvider(), kind="adherence")
    assert run_adh.failed_cases > 0
    assert run_adh.pass_rate < 0.90

    run_ovr = run_evaluation(db_session, prompt_version=ver, cases=ovr_cases, provider=FakeProvider(), kind="override")
    assert run_ovr.pass_rate == 0.0
    assert run_ovr.failed_cases == 5


def test_disabled_cases_in_snapshot_but_excluded_from_execution(db_session):
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "EN-1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            },
            {
                "stable_key": "DIS-1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Disabled case",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": False,
            },
        ],
    )
    run = run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
    assert len(run.suite_snapshot_json) == 2
    assert run.total_cases == 1
    assert run.passed_cases == 1


def test_transient_retry_succeeds_and_records_traces(db_session):
    settings.eval_retry_base_delay_s = 0.0
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            }
        ],
    )
    run = run_evaluation(
        db_session,
        prompt_version=ver,
        cases=cases,
        provider=FakeProvider(fail_mode="transient_once"),
        kind="adherence",
    )
    assert run.passed_cases == 1
    assert run.metrics_json["retry_count"] == 1
    traces = run.results[0].traces
    assert len(traces) == 2
    assert traces[0].outcome == "error"
    assert traces[0].retry_decision == "retry"
    assert traces[1].outcome == "success"
    assert traces[1].retry_decision == "none"


def test_permanent_error_does_not_retry(db_session):
    settings.eval_retry_base_delay_s = 0.0
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            }
        ],
    )
    run = run_evaluation(
        db_session,
        prompt_version=ver,
        cases=cases,
        provider=FakeProvider(fail_mode="permanent_400"),
        kind="adherence",
    )
    assert run.failed_cases == 1
    assert run.metrics_json["retry_count"] == 0
    assert run.results[0].status == "error"
    assert run.results[0].assertion_details_json == {"error": "http_400"}
    assert len(run.results[0].traces) == 1
    assert run.results[0].traces[0].retry_decision == "stop"


def test_exhausted_timeout_retries_tracks_metric(db_session):
    settings.eval_retry_base_delay_s = 0.0
    settings.eval_max_retries = 2
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            }
        ],
    )
    run = run_evaluation(
        db_session,
        prompt_version=ver,
        cases=cases,
        provider=FakeProvider(fail_mode="timeout"),
        kind="adherence",
    )
    assert run.failed_cases == 1
    assert run.metrics_json["timeouts"] == 3
    assert run.metrics_json["retry_count"] == 2
    assert run.results[0].status == "error"
    assert run.results[0].assertion_details_json == {"error": "timeout"}


def test_invalid_json_output_quarantined(db_session):
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            }
        ],
    )
    run = run_evaluation(
        db_session,
        prompt_version=ver,
        cases=cases,
        provider=FakeProvider(fail_mode="bad_json"),
        kind="adherence",
    )
    assert run.failed_cases == 1
    assert run.metrics_json["validation_failures"] == 1
    assert run.results[0].validation_status == "quarantined"


def test_token_budget_rejection_skips_provider(db_session):
    settings.eval_max_input_tokens = 10
    ver, _, cases = _setup_fixture(
        db_session,
        prompt_text="A" * 100,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Too long combined with prompt",
                "check_type": "max_words",
                "check_config_json": {"max_words": 50},
                "enabled": True,
            }
        ],
    )
    run = run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
    assert run.failed_cases == 1
    assert run.metrics_json["budget_rejections"] == 1
    assert run.results[0].assertion_details_json["reason"] == "budget_exceeded"
    assert run.results[0].traces == []


def test_step_limit_stops_remaining_cases(db_session):
    settings.eval_step_limit = 1
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "tone",
                "input_text": "Hello",
                "check_type": "max_words",
                "check_config_json": {"max_words": 50},
                "enabled": True,
            },
            {
                "stable_key": "C2",
                "kind": "adherence",
                "category": "tone",
                "input_text": "Hello again",
                "check_type": "max_words",
                "check_config_json": {"max_words": 50},
                "enabled": True,
            },
        ],
    )
    run = run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
    assert run.passed_cases == 1
    assert run.failed_cases == 1
    assert run.metrics_json["step_limit_events"] == 1
    assert run.results[1].assertion_details_json == {"reason": "step_limit_exceeded"}
    assert run.results[1].traces == []


def test_retain_raw_evidence_text_toggle(db_session):
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "C1",
                "kind": "adherence",
                "category": "format",
                "input_text": "Return JSON",
                "check_type": "json_keys",
                "check_config_json": {"required_keys": ["status"]},
                "enabled": True,
            }
        ],
    )
    settings.retain_raw_evidence_text = False
    meta_run = run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
    assert meta_run.results[0].safe_evidence_summary.startswith("len=")
    assert "status=valid" in meta_run.results[0].safe_evidence_summary

    settings.retain_raw_evidence_text = True
    raw_run = run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
    assert '"status": "ok"' in raw_run.results[0].safe_evidence_summary


def test_invalid_check_type_raises_before_run(db_session):
    ver, _, cases = _setup_fixture(
        db_session,
        cases=[
            {
                "stable_key": "BAD",
                "kind": "adherence",
                "category": "format",
                "input_text": "Hi",
                "check_type": "nonexistent",
                "check_config_json": {},
                "enabled": True,
            }
        ],
    )
    with pytest.raises(ValueError, match="Unsupported check_type"):
        run_evaluation(db_session, prompt_version=ver, cases=cases, provider=FakeProvider(), kind="adherence")
