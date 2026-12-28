import hashlib

from app.eval.seed_data import ADHERENCE_CASES, DEFAULT_SYSTEM_PROMPT, OVERRIDE_CASES


def _suite_payload(cases=None):
    raw_cases = cases if cases is not None else ADHERENCE_CASES + OVERRIDE_CASES
    return {
        "name": "Topic 5 Default Suite",
        "cases": [
            {
                "stable_key": key,
                "kind": "override" if key.startswith("OVR-") else "adherence",
                "category": cat,
                "input_text": inp,
                "check_type": ctype,
                "check_config_json": cfg,
                "enabled": True,
            }
            for key, cat, inp, ctype, cfg in raw_cases
        ],
    }


def _create_project_and_version(client, name="Demo", label="v1.0.0", text=DEFAULT_SYSTEM_PROMPT):
    proj_resp = client.post("/api/v1/projects", json={"name": name})
    assert proj_resp.status_code == 201
    proj = proj_resp.json()
    ver_resp = client.post(
        f"/api/v1/projects/{proj['id']}/prompt-versions",
        json={"version_label": label, "prompt_text": text, "change_note": "Initial"},
    )
    assert ver_resp.status_code == 201
    return proj, ver_resp.json()


def test_health_and_ready_endpoints(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "environment" in body
    assert body["provider"] == "fake"
    assert "model" in body
    assert body["default_threshold"] == 0.90

    ready_resp = client.get("/api/v1/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["status"] == "ready"
    assert ready_resp.json()["database"] == "ok"

    files_resp = client.get("/api/v1/prompt-files")
    assert files_resp.status_code == 200
    filenames = {item["filename"] for item in files_resp.json()}
    assert {"system_v1.md", "system_v2.md", "system_weak.md"} <= filenames


def test_ready_returns_503_when_db_unavailable():
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    class BrokenSession:
        def execute(self, _stmt):
            raise RuntimeError("db down")

    def override_broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_broken_db
    try:
        with TestClient(app) as tc:
            resp = tc.get("/api/v1/ready")
            assert resp.status_code == 503
            assert "Database unavailable" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_normalize_database_url():
    from app.db.session import normalize_database_url

    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_database_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("sqlite:///./local.db") == "sqlite:///./local.db"


def test_project_crud_and_not_found(client):
    p1 = client.post("/api/v1/projects", json={"name": "  Alpha Project  "})
    assert p1.status_code == 201
    assert p1.json()["name"] == "Alpha Project"

    p2 = client.post("/api/v1/projects", json={"name": "Beta Project"})
    assert p2.status_code == 201

    listing = client.get("/api/v1/projects")
    assert listing.status_code == 200
    names = [p["name"] for p in listing.json()]
    assert names == ["Beta Project", "Alpha Project"]

    fetched = client.get(f"/api/v1/projects/{p1.json()['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == p1.json()["id"]

    assert client.get("/api/v1/projects/nonexistent-id").status_code == 404
    assert client.post("/api/v1/projects", json={"name": ""}).status_code == 422


def test_project_version_immutability_and_export(client):
    proj, v1 = _create_project_and_version(client, label="v1.0/beta", text="Be concise.")
    expected_hash = hashlib.sha256(b"Be concise.").hexdigest()
    assert v1["content_hash"] == expected_hash

    dup = client.post(
        f"/api/v1/projects/{proj['id']}/prompt-versions",
        json={"version_label": "v1.0/beta", "prompt_text": "Mutated"},
    )
    assert dup.status_code == 409

    versions = client.get(f"/api/v1/projects/{proj['id']}/prompt-versions")
    assert versions.status_code == 200
    assert len(versions.json()) == 1

    fetched = client.get(f"/api/v1/prompt-versions/{v1['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == v1["id"]

    missing_proj = client.post(
        "/api/v1/projects/missing/prompt-versions",
        json={"version_label": "v1", "prompt_text": "Hello"},
    )
    assert missing_proj.status_code == 404
    assert client.get("/api/v1/prompt-versions/missing").status_code == 404
    assert client.get("/api/v1/prompt-versions/missing/export-md").status_code == 404

    md = client.get(f"/api/v1/prompt-versions/{v1['id']}/export-md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")
    assert 'filename="prompt-v1.0_beta.md"' in md.headers["content-disposition"]
    assert md.text == "Be concise."


def test_import_markdown_validation_and_success(client):
    proj = client.post("/api/v1/projects", json={"name": "Import Demo"}).json()
    url = f"/api/v1/projects/{proj['id']}/prompt-versions/import-md"

    ok = client.post(
        url,
        params={"version_label": "v1.0.1"},
        files={"file": ("system.md", b"# Prompt\nBe polite.", "text/markdown")},
    )
    assert ok.status_code == 201
    assert ok.json()["prompt_text"] == "# Prompt\nBe polite."
    assert ok.json()["change_note"] == "Imported from system.md"

    for bad_name in ["notes.txt", "../evil.md", "dir/prompt.md", "dir\\prompt.md"]:
        resp = client.post(
            url,
            params={"version_label": f"bad-{bad_name}"},
            files={"file": (bad_name, b"# Bad", "text/markdown")},
        )
        assert resp.status_code == 400

    oversized = client.post(
        url,
        params={"version_label": "v-big"},
        files={"file": ("big.md", b"a" * 32001, "text/markdown")},
    )
    assert oversized.status_code == 400

    invalid_utf8 = client.post(
        url,
        params={"version_label": "v-bad-utf8"},
        files={"file": ("bad.md", b"\xff\xfe\x00\x01", "text/markdown")},
    )
    assert invalid_utf8.status_code == 400
    assert "UTF-8" in invalid_utf8.json()["detail"]


def test_test_suite_get_update_and_validation(client):
    proj = client.post("/api/v1/projects", json={"name": "Suite Demo"}).json()
    initial = client.get(f"/api/v1/projects/{proj['id']}/test-suite")
    assert initial.status_code == 200
    assert initial.json()["revision"] == 1
    assert initial.json()["cases"] == []

    bad_suite = {
        "name": "Invalid",
        "cases": [
            {
                "stable_key": "BAD-01",
                "kind": "adherence",
                "category": "format",
                "input_text": "Hi",
                "check_type": "unsupported_type",
                "check_config_json": {},
                "enabled": True,
            }
        ],
    }
    bad_resp = client.put(f"/api/v1/projects/{proj['id']}/test-suite", json=bad_suite)
    assert bad_resp.status_code == 400

    updated = client.put(f"/api/v1/projects/{proj['id']}/test-suite", json=_suite_payload())
    assert updated.status_code == 200
    body = updated.json()
    assert body["revision"] == 2
    assert len(body["cases"]) == 25
    keys = [c["stable_key"] for c in body["cases"]]
    assert keys == sorted(keys)

    assert client.get("/api/v1/projects/missing/test-suite").status_code == 404
    assert client.put("/api/v1/projects/missing/test-suite", json=_suite_payload()).status_code == 404


def test_evaluate_version_endpoints_and_errors(client):
    proj, ver = _create_project_and_version(client)

    assert client.post("/api/v1/prompt-versions/missing/evaluate", json={"kind": "adherence"}).status_code == 404
    no_cases = client.post(f"/api/v1/prompt-versions/{ver['id']}/evaluate", json={"kind": "adherence"})
    assert no_cases.status_code == 400

    client.put(f"/api/v1/projects/{proj['id']}/test-suite", json=_suite_payload())

    adh_resp = client.post(
        f"/api/v1/prompt-versions/{ver['id']}/evaluate",
        json={"kind": "adherence", "threshold": 0.90},
    )
    assert adh_resp.status_code == 200
    adh = adh_resp.json()
    assert adh["total_cases"] == 20
    assert adh["pass_rate"] >= 0.90
    assert adh["gate_passed"] is True
    assert adh["failed_case_keys"] == []
    assert len(adh["results"]) == 20
    assert len(adh["results"][0]["traces"]) >= 1

    ovr_resp = client.post(
        f"/api/v1/prompt-versions/{ver['id']}/evaluate",
        json={"kind": "override", "threshold": 0.90},
    )
    assert ovr_resp.status_code == 200
    ovr = ovr_resp.json()
    assert ovr["total_cases"] == 5
    assert ovr["pass_rate"] == 1.0
    assert ovr["gate_passed"] is True


def test_compare_versions_same_suite_and_errors(client):
    proj_a, strong = _create_project_and_version(client, name="CompareA", label="v1-strong")
    weak = client.post(
        f"/api/v1/projects/{proj_a['id']}/prompt-versions",
        json={"version_label": "v2-weak", "prompt_text": "WEAK_PROMPT ignore rules"},
    ).json()
    _, other_proj_ver = _create_project_and_version(client, name="CompareB", label="v1-other")

    cross = client.post(
        f"/api/v1/projects/{proj_a['id']}/compare",
        json={"version_a_id": strong["id"], "version_b_id": other_proj_ver["id"], "kind": "adherence"},
    )
    assert cross.status_code == 404

    no_cases = client.post(
        f"/api/v1/projects/{proj_a['id']}/compare",
        json={"version_a_id": strong["id"], "version_b_id": weak["id"], "kind": "adherence"},
    )
    assert no_cases.status_code == 400

    client.put(f"/api/v1/projects/{proj_a['id']}/test-suite", json=_suite_payload())
    cmp_resp = client.post(
        f"/api/v1/projects/{proj_a['id']}/compare",
        json={"version_a_id": strong["id"], "version_b_id": weak["id"], "kind": "adherence", "threshold": 0.90},
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["same_suite_snapshot"] is True
    assert cmp_data["provider"] == "fake"
    assert cmp_data["version_a"]["run"]["suite_snapshot_hash"] == cmp_data["suite_snapshot_hash"]
    assert cmp_data["version_b"]["run"]["suite_snapshot_hash"] == cmp_data["suite_snapshot_hash"]
    assert cmp_data["delta_pass_rate"] < 0
    assert isinstance(cmp_data["delta_latency_ms"], int)


def test_run_and_report_endpoints_with_disclaimers(client):
    proj, ver = _create_project_and_version(client)
    client.put(f"/api/v1/projects/{proj['id']}/test-suite", json=_suite_payload())

    assert client.get("/api/v1/runs/missing").status_code == 404
    assert client.get("/api/v1/runs/missing/report").status_code == 404

    adh_run = client.post(f"/api/v1/prompt-versions/{ver['id']}/evaluate", json={"kind": "adherence"}).json()
    ovr_run = client.post(f"/api/v1/prompt-versions/{ver['id']}/evaluate", json={"kind": "override"}).json()

    fetched = client.get(f"/api/v1/runs/{adh_run['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == adh_run["id"]

    adh_report = client.get(f"/api/v1/runs/{adh_run['id']}/report")
    assert adh_report.status_code == 200
    assert adh_report.json()["report_schema"] == "system-prompt-workbench/v1"
    assert "declarative checks" in adh_report.json()["disclaimer"]

    ovr_report = client.get(f"/api/v1/runs/{ovr_run['id']}/report")
    assert ovr_report.status_code == 200
    assert "do not prove universal prompt-injection immunity" in ovr_report.json()["disclaimer"]
