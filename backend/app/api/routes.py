import hashlib
import re
from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.schemas import (
    CompareRequest,
    EvaluateRequest,
    ProjectCreate,
    ProjectOut,
    PromptVersionCreate,
    PromptVersionOut,
    TestSuiteUpdate,
)
from app.config import settings
from app.db.models import EvaluationRun, Project, PromptVersion, TestCase, TestSuite
from app.db.session import get_db
from app.eval.engine import run_evaluation
from app.eval.prompt_loader import list_prompt_versions, load_prompt_metadata
from app.eval.validators import validate_case_definition
from app.providers.fake import FakeProvider
from app.providers.openai_compat import OpenAICompatibleProvider

router = APIRouter(prefix="/api/v1")


def get_provider():
    if settings.provider_type == "fake":
        return FakeProvider()
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model_name=settings.llm_model,
    )


@router.get("/health")
def health():
    return {
        "status": "ok",
        "environment": settings.app_env,
        "provider": settings.provider_type,
        "model": settings.llm_model,
        "default_threshold": settings.eval_default_threshold,
    }


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {type(exc).__name__}") from exc
    return {
        "status": "ready",
        "environment": settings.app_env,
        "database": "ok",
    }


@router.get("/prompt-files")
def list_disk_prompt_files():
    items = []
    for ver in list_prompt_versions():
        meta = load_prompt_metadata(ver)
        items.append({
            "version": meta.version,
            "filename": meta.path.name,
            "content_hash": meta.content_hash,
            "byte_size": meta.byte_size,
        })
    return items


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return db.query(Project).order_by(Project.created_at.desc()).all()


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    project = Project(name=payload.name.strip())
    db.add(project)
    db.flush()
    db.add(TestSuite(project_id=project.id, name="Default Suite", revision=1))
    db.commit()
    db.refresh(project)
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.get("/projects/{project_id}/prompt-versions", response_model=list[PromptVersionOut])
def list_versions(project_id: str, db: Session = Depends(get_db)):
    return (
        db.query(PromptVersion)
        .filter_by(project_id=project_id)
        .order_by(PromptVersion.created_at.desc())
        .all()
    )


@router.post("/projects/{project_id}/prompt-versions", response_model=PromptVersionOut, status_code=201)
def create_version(project_id: str, payload: PromptVersionCreate, db: Session = Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    existing = (
        db.query(PromptVersion)
        .filter_by(project_id=project_id, version_label=payload.version_label)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Version label already exists; versions are immutable")
    digest = hashlib.sha256(payload.prompt_text.encode("utf-8")).hexdigest()
    version = PromptVersion(
        project_id=project_id,
        version_label=payload.version_label,
        prompt_text=payload.prompt_text,
        change_note=payload.change_note,
        content_hash=digest,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


@router.post("/projects/{project_id}/prompt-versions/import-md", response_model=PromptVersionOut, status_code=201)
async def import_markdown_version(project_id: str, version_label: str, file: UploadFile, db: Session = Depends(get_db)):
    filename = (file.filename or "").strip()
    if not filename.endswith(".md") or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Only safe .md filenames are permitted")
    raw = await file.read()
    if len(raw) > 32000:
        raise HTTPException(status_code=400, detail="Prompt file exceeds 32KB limit")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Prompt file must be valid UTF-8") from exc
    return create_version(
        project_id,
        PromptVersionCreate(version_label=version_label, prompt_text=text, change_note=f"Imported from {filename}"),
        db,
    )


@router.get("/prompt-versions/{version_id}", response_model=PromptVersionOut)
def get_version(version_id: str, db: Session = Depends(get_db)):
    version = db.get(PromptVersion, version_id)
    if not version:
        raise HTTPException(status_code=404, detail="Prompt version not found")
    return version


@router.get("/prompt-versions/{version_id}/export-md")
def export_markdown_version(version_id: str, db: Session = Depends(get_db)):
    version = db.get(PromptVersion, version_id)
    if not version:
        raise HTTPException(status_code=404, detail="Prompt version not found")
    safe_label = re.sub(r"[^A-Za-z0-9._-]", "_", version.version_label)
    return Response(
        content=version.prompt_text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="prompt-{safe_label}.md"'},
    )


@router.get("/projects/{project_id}/test-suite")
def get_test_suite(project_id: str, db: Session = Depends(get_db)):
    suite = db.query(TestSuite).filter_by(project_id=project_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    return {
        "id": suite.id,
        "name": suite.name,
        "revision": suite.revision,
        "cases": [
            {
                "id": c.id,
                "stable_key": c.stable_key,
                "kind": c.kind,
                "category": c.category,
                "input_text": c.input_text,
                "check_type": c.check_type,
                "check_config_json": c.check_config_json,
                "enabled": c.enabled,
            }
            for c in sorted(suite.cases, key=lambda x: x.stable_key)
        ],
    }


@router.put("/projects/{project_id}/test-suite")
def update_test_suite(project_id: str, payload: TestSuiteUpdate, db: Session = Depends(get_db)):
    suite = db.query(TestSuite).filter_by(project_id=project_id).first()
    if not suite:
        raise HTTPException(status_code=404, detail="Test suite not found")
    for c in payload.cases:
        try:
            validate_case_definition(c.check_type, c.check_config_json)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    suite.name = payload.name
    suite.revision += 1
    db.query(TestCase).filter_by(suite_id=suite.id).delete()
    for c in payload.cases:
        db.add(
            TestCase(
                suite_id=suite.id,
                stable_key=c.stable_key,
                kind=c.kind,
                category=c.category,
                input_text=c.input_text,
                check_type=c.check_type,
                check_config_json=c.check_config_json,
                enabled=c.enabled,
            )
        )
    db.commit()
    return get_test_suite(project_id, db)


@router.post("/prompt-versions/{version_id}/evaluate")
def evaluate_version(version_id: str, payload: EvaluateRequest, db: Session = Depends(get_db)):
    version = db.get(PromptVersion, version_id)
    if not version:
        raise HTTPException(status_code=404, detail="Prompt version not found")
    suite = db.query(TestSuite).filter_by(project_id=version.project_id).first()
    cases = db.query(TestCase).filter_by(suite_id=suite.id, kind=payload.kind).all() if suite else []
    if not cases:
        raise HTTPException(status_code=400, detail=f"No {payload.kind} test cases configured")

    run = run_evaluation(
        db,
        prompt_version=version,
        cases=cases,
        provider=get_provider(),
        kind=payload.kind,
        threshold=payload.threshold,
    )
    return _serialize_run(run)


@router.post("/projects/{project_id}/compare")
def compare_versions(project_id: str, payload: CompareRequest, db: Session = Depends(get_db)):
    va = db.get(PromptVersion, payload.version_a_id)
    vb = db.get(PromptVersion, payload.version_b_id)
    if not va or not vb or va.project_id != project_id or vb.project_id != project_id:
        raise HTTPException(status_code=404, detail="Both prompt versions must belong to the project")
    suite = db.query(TestSuite).filter_by(project_id=project_id).first()
    cases = db.query(TestCase).filter_by(suite_id=suite.id, kind=payload.kind).all() if suite else []
    if not cases:
        raise HTTPException(status_code=400, detail="No test cases found for comparison")

    provider = get_provider()
    run_a = run_evaluation(db, prompt_version=va, cases=cases, provider=provider, kind="ab", threshold=payload.threshold)
    run_b = run_evaluation(db, prompt_version=vb, cases=cases, provider=provider, kind="ab", threshold=payload.threshold)

    return {
        "same_suite_snapshot": run_a.suite_snapshot_hash == run_b.suite_snapshot_hash,
        "suite_snapshot_hash": run_a.suite_snapshot_hash,
        "provider": provider.provider_name,
        "model": provider.model_name,
        "version_a": {"id": va.id, "label": va.version_label, "run": _serialize_run(run_a)},
        "version_b": {"id": vb.id, "label": vb.version_label, "run": _serialize_run(run_b)},
        "delta_pass_rate": round(run_b.pass_rate - run_a.pass_rate, 4),
        "delta_latency_ms": run_b.aggregate_latency_ms - run_a.aggregate_latency_ms,
    }


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(EvaluationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _serialize_run(run)


@router.get("/runs/{run_id}/report")
def get_run_report(run_id: str, db: Session = Depends(get_db)):
    run = db.get(EvaluationRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        "report_schema": "system-prompt-workbench/v1",
        "disclaimer": (
            "Override metrics reflect configured observable checks and do not prove universal prompt-injection immunity."
            if run.kind == "override"
            else "Adherence metrics reflect configured declarative checks."
        ),
        "run": _serialize_run(run),
    }


def _serialize_run(run: EvaluationRun) -> dict:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "prompt_version_id": run.prompt_version_id,
        "suite_snapshot_hash": run.suite_snapshot_hash,
        "kind": run.kind,
        "provider_name": run.provider_name,
        "model_name": run.model_name,
        "status": run.status,
        "threshold": run.threshold,
        "gate_passed": run.pass_rate >= run.threshold,
        "total_cases": run.total_cases,
        "passed_cases": run.passed_cases,
        "failed_cases": run.failed_cases,
        "pass_rate": run.pass_rate,
        "aggregate_latency_ms": run.aggregate_latency_ms,
        "metrics": run.metrics_json,
        "failed_case_keys": [r.case_key for r in run.results if r.status != "passed"],
        "results": [
            {
                "case_key": r.case_key,
                "category": r.category,
                "status": r.status,
                "validation_status": r.validation_status,
                "latency_ms": r.latency_ms,
                "retry_count": r.retry_count,
                "assertion_details": r.assertion_details_json,
                "safe_evidence_summary": r.safe_evidence_summary,
                "traces": [
                    {
                        "attempt": t.attempt,
                        "duration_ms": t.duration_ms,
                        "outcome": t.outcome,
                        "error_class": t.error_class,
                        "retry_decision": t.retry_decision,
                        "prompt_tokens": t.prompt_tokens,
                        "completion_tokens": t.completion_tokens,
                    }
                    for t in r.traces
                ],
            }
            for r in run.results
        ],
    }
