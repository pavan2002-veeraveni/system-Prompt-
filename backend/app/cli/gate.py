import argparse
import json
import logging
import os
import sys

from app.config import settings
from app.db.models import EvaluationRun, PromptVersion, TestCase, TestSuite
from app.db.session import SessionLocal
from app.eval.engine import run_evaluation
from app.providers.fake import FakeProvider
from app.providers.openai_compat import OpenAICompatibleProvider


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="System Prompt Workbench Regression Gate")
    parser.add_argument("--run-id", help="Evaluate an existing saved run ID")
    parser.add_argument("--version-id", help="Run evaluation against a prompt version ID")
    parser.add_argument("--kind", default="adherence", choices=["adherence", "override"])
    parser.add_argument("--threshold", type=float, default=settings.eval_default_threshold)
    parser.add_argument("--provider", default=settings.provider_type, choices=["openai_compat", "fake"])
    parser.add_argument("--out", help="Optional path to write JSON evidence report")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.run_id:
            run = db.get(EvaluationRun, args.run_id)
            if not run or run.status != "completed":
                print("GATE FAIL: Run missing or incomplete.", file=sys.stderr)
                return 2
        elif args.version_id:
            version = db.get(PromptVersion, args.version_id)
            if not version:
                print("GATE FAIL: Prompt version not found.", file=sys.stderr)
                return 2
            suite = db.query(TestSuite).filter_by(project_id=version.project_id).first()
            cases = db.query(TestCase).filter_by(suite_id=suite.id, kind=args.kind).all() if suite else []
            if not cases:
                print("GATE FAIL: No test cases found.", file=sys.stderr)
                return 2
            provider = (
                FakeProvider()
                if args.provider == "fake"
                else OpenAICompatibleProvider(
                    base_url=settings.llm_base_url,
                    api_key=settings.llm_api_key,
                    model_name=settings.llm_model,
                )
            )
            run = run_evaluation(
                db,
                prompt_version=version,
                cases=cases,
                provider=provider,
                kind=args.kind,
                threshold=args.threshold,
            )
        else:
            print("GATE FAIL: Provide --run-id or --version-id.", file=sys.stderr)
            return 2

        report = {
            "evidence_mode": "deterministic_offline_fixture" if run.provider_name == "fake" else "live_llm_provider",
            "run_id": run.id,
            "kind": run.kind,
            "provider": run.provider_name,
            "model": run.model_name,
            "pass_rate": run.pass_rate,
            "threshold": args.threshold,
            "passed_cases": run.passed_cases,
            "total_cases": run.total_cases,
            "metrics": run.metrics_json,
            "gate_passed": run.pass_rate >= args.threshold,
        }
        if args.out:
            out_dir = os.path.dirname(args.out)
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)

        print(json.dumps(report, indent=2))
        return 0 if report["gate_passed"] else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
