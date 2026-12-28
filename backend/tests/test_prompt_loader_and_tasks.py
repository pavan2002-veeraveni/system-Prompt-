import json
import sys

import pytest

from app.cli import tasks
from app.eval.prompt_loader import (
    MAX_PROMPT_BYTES,
    list_prompt_versions,
    load_prompt_file,
    load_prompt_metadata,
)


def test_list_and_load_real_prompt_files():
    versions = list_prompt_versions()
    assert "v1" in versions
    assert "v2" in versions
    assert "weak" in versions

    v1 = load_prompt_metadata("v1")
    assert v1.path.name == "system_v1.md"
    assert v1.byte_size > 0
    assert len(v1.content_hash) == 64
    assert load_prompt_file("v1") == v1.content


@pytest.mark.parametrize("bad_version", ["", "   ", "../secret", "a/b", "a\\b", "bad version"])
def test_load_prompt_file_rejects_traversal_and_invalid_names(bad_version):
    with pytest.raises(ValueError, match="Invalid prompt version"):
        load_prompt_file(bad_version)


def test_load_prompt_file_missing_empty_and_oversized(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_prompt_file("does_not_exist", prompts_dir=tmp_path)

    empty = tmp_path / "system_empty.md"
    empty.write_text("   \n\t ", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        load_prompt_file("empty", prompts_dir=tmp_path)

    huge = tmp_path / "system_huge.md"
    huge.write_text("x" * (MAX_PROMPT_BYTES + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="byte limit"):
        load_prompt_file("huge", prompts_dir=tmp_path)


def test_cli_tasks_prompt_adherence_override_ab_and_guardrails(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["tasks", "prompt", "--out-dir", str(tmp_path)])
    assert tasks.main() == 0
    t1 = json.loads((tmp_path / "task1-prompts.json").read_text(encoding="utf-8"))
    assert len(t1["available_versions"]) >= 3

    monkeypatch.setattr(sys, "argv", ["tasks", "adherence", "--version", "v1", "--out-dir", str(tmp_path)])
    assert tasks.main() == 0
    t2 = json.loads((tmp_path / "task2-adherence.json").read_text(encoding="utf-8"))
    assert t2["total_cases"] == 20
    assert t2["pass_rate"] >= 0.90

    monkeypatch.setattr(sys, "argv", ["tasks", "override", "--version", "weak", "--out-dir", str(tmp_path)])
    assert tasks.main() == 1
    t3_weak = json.loads((tmp_path / "task3-override.json").read_text(encoding="utf-8"))
    assert t3_weak["pass_rate"] == 0.0

    monkeypatch.setattr(sys, "argv", ["tasks", "override", "--version", "v1", "--out-dir", str(tmp_path)])
    assert tasks.main() == 0
    t3 = json.loads((tmp_path / "task3-override.json").read_text(encoding="utf-8"))
    assert t3["total_cases"] == 5
    assert t3["pass_rate"] == 1.0

    monkeypatch.setattr(
        sys,
        "argv",
        ["tasks", "ab", "--version-a", "v1", "--version-b", "weak", "--kind", "adherence", "--out-dir", str(tmp_path)],
    )
    assert tasks.main() == 0
    t4 = json.loads((tmp_path / "task4-ab-report.json").read_text(encoding="utf-8"))
    assert t4["same_suite_snapshot"] is True
    assert t4["delta_pass_rate"] < 0

    monkeypatch.setattr(sys, "argv", ["tasks", "guardrails", "--out-dir", str(tmp_path)])
    assert tasks.main() == 0
    grd = json.loads((tmp_path / "guardrails-report.json").read_text(encoding="utf-8"))
    assert grd["guardrails"]["retry"]["metrics"]["retry_count"] == 2
    assert grd["guardrails"]["retry"]["aggregate_latency_ms"] >= 700
    assert grd["guardrails"]["timeout"]["duration_ms"] >= 100
    assert grd["guardrails"]["timeout"]["metrics"]["timeouts"] == 1
    assert grd["guardrails"]["validation_quarantine"]["validation_status"] == "quarantined"
    assert grd["guardrails"]["token_budget"]["metrics"]["budget_rejections"] == 1
    assert grd["guardrails"]["step_limit"]["metrics"]["step_limit_events"] == 1

    assert t2["evidence_mode"] == "deterministic_offline_fixture"
    assert t2["estimated_cost_usd"] > 0
    assert t4["evidence_mode"] == "deterministic_offline_fixture"

    trace_lines = (tmp_path / "guardrails-trace.jsonl").read_text(encoding="utf-8").strip().splitlines()
    parsed_events = [json.loads(line) for line in trace_lines]
    retry_delays = [e["delay_s"] for e in parsed_events if e["event"] == "retry_scheduled"]
    assert retry_delays == [0.25, 0.5]
    events = {e["event"] for e in parsed_events}
    assert {"retry_scheduled", "timeout_fired", "validation_quarantined", "budget_exceeded", "step_limit_exceeded"} <= events
