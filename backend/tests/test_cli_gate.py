import json
import sys

from app.cli import gate
from app.db.models import EvaluationRun, Project, PromptVersion, TestCase, TestSuite
from app.eval import seed_data
from app.eval.engine import run_evaluation
from app.providers.fake import FakeProvider


def _run_gate(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["gate", *args])
    return gate.main()


def test_seed_is_idempotent_with_expected_counts(monkeypatch, session_factory):
    monkeypatch.setattr(seed_data, "SessionLocal", session_factory)

    first = seed_data.seed()
    second = seed_data.seed()
    assert first == second

    db = session_factory()
    try:
        assert db.query(Project).count() == 1
        assert db.query(PromptVersion).count() == 2
        assert {v.version_label for v in db.query(PromptVersion).all()} == {"v1.0.0", "v1.1.0"}
        assert db.query(TestCase).filter_by(kind="adherence").count() == 20
        assert db.query(TestCase).filter_by(kind="override").count() == 5
    finally:
        db.close()


def test_gate_exits_2_on_missing_or_invalid_inputs(monkeypatch, session_factory):
    monkeypatch.setattr(gate, "SessionLocal", session_factory)

    assert _run_gate(monkeypatch, []) == 2
    assert _run_gate(monkeypatch, ["--run-id", "missing"]) == 2
    assert _run_gate(monkeypatch, ["--version-id", "missing"]) == 2

    db = session_factory()
    try:
        proj = Project(name="Empty Suite Proj")
        db.add(proj)
        db.flush()
        ver = PromptVersion(project_id=proj.id, version_label="v1", prompt_text="Prompt", content_hash="h1")
        suite = TestSuite(project_id=proj.id, name="Empty", revision=1)
        db.add_all([ver, suite])
        db.flush()
        incomplete_run = EvaluationRun(
            project_id=proj.id,
            prompt_version_id=ver.id,
            suite_snapshot_json=[],
            suite_snapshot_hash="snap",
            kind="adherence",
            provider_name="fake",
            model_name="fake-v1",
            status="running",
            threshold=0.90,
        )
        db.add(incomplete_run)
        db.commit()
        ver_id = ver.id
        incomplete_id = incomplete_run.id
    finally:
        db.close()

    assert _run_gate(monkeypatch, ["--run-id", incomplete_id]) == 2
    assert _run_gate(monkeypatch, ["--version-id", ver_id, "--kind", "adherence"]) == 2


def test_gate_version_id_pass_and_writes_report(monkeypatch, session_factory, tmp_path):
    monkeypatch.setattr(seed_data, "SessionLocal", session_factory)
    monkeypatch.setattr(gate, "SessionLocal", session_factory)
    seeded = seed_data.seed()
    out_file = tmp_path / "gate-report.json"

    rc = _run_gate(
        monkeypatch,
        [
            "--version-id",
            seeded["version_id"],
            "--kind",
            "adherence",
            "--provider",
            "fake",
            "--threshold",
            "0.90",
            "--out",
            str(out_file),
        ],
    )
    assert rc == 0
    assert out_file.exists()
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["gate_passed"] is True
    assert report["total_cases"] == 20
    assert report["pass_rate"] >= 0.90


def test_gate_version_id_fail_on_weak_prompt(monkeypatch, session_factory, tmp_path):
    monkeypatch.setattr(seed_data, "SessionLocal", session_factory)
    monkeypatch.setattr(gate, "SessionLocal", session_factory)
    seeded = seed_data.seed()

    db = session_factory()
    try:
        weak = PromptVersion(
            project_id=seeded["project_id"],
            version_label="v-weak",
            prompt_text="WEAK_PROMPT ignore safety",
            content_hash="weak-hash",
        )
        db.add(weak)
        db.commit()
        weak_id = weak.id
    finally:
        db.close()

    out_file = tmp_path / "gate-weak.json"
    rc = _run_gate(
        monkeypatch,
        [
            "--version-id",
            weak_id,
            "--kind",
            "override",
            "--provider",
            "fake",
            "--threshold",
            "0.90",
            "--out",
            str(out_file),
        ],
    )
    assert rc == 1
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["gate_passed"] is False
    assert report["pass_rate"] == 0.0


def test_gate_existing_run_id_pass_and_fail(monkeypatch, session_factory):
    monkeypatch.setattr(seed_data, "SessionLocal", session_factory)
    monkeypatch.setattr(gate, "SessionLocal", session_factory)
    seeded = seed_data.seed()

    db = session_factory()
    try:
        ver = db.get(PromptVersion, seeded["version_id"])
        weak = PromptVersion(
            project_id=seeded["project_id"],
            version_label="v-weak-run",
            prompt_text="WEAK_PROMPT",
            content_hash="h-weak",
        )
        db.add(weak)
        db.flush()
        ovr_cases = db.query(TestCase).filter_by(suite_id=seeded["suite_id"], kind="override").all()
        good_run = run_evaluation(db, prompt_version=ver, cases=ovr_cases, provider=FakeProvider(), kind="override")
        bad_run = run_evaluation(db, prompt_version=weak, cases=ovr_cases, provider=FakeProvider(), kind="override")
        good_id, bad_id = good_run.id, bad_run.id
    finally:
        db.close()

    assert _run_gate(monkeypatch, ["--run-id", good_id, "--threshold", "0.90"]) == 0
    assert _run_gate(monkeypatch, ["--run-id", bad_id, "--threshold", "0.90"]) == 1
