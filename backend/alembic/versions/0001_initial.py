"""Initial schema for System Prompt Workbench

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_label", sa.String(64), nullable=False),
        sa.Column("prompt_text", sa.Text, nullable=False),
        sa.Column("change_note", sa.String(500)),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "version_label", name="uq_project_version_label"),
    )
    op.create_index("ix_prompt_versions_project", "prompt_versions", ["project_id"])

    op.create_table(
        "test_suites",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False, default=1),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "test_cases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("suite_id", sa.String(36), sa.ForeignKey("test_suites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stable_key", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("input_text", sa.Text, nullable=False),
        sa.Column("check_type", sa.String(64), nullable=False),
        sa.Column("check_config_json", sa.JSON, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, default=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("suite_id", "stable_key", name="uq_suite_case_key"),
    )

    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("prompt_version_id", sa.String(36), sa.ForeignKey("prompt_versions.id"), nullable=False),
        sa.Column("suite_snapshot_json", sa.JSON, nullable=False),
        sa.Column("suite_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("provider_name", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("threshold", sa.Float, nullable=False),
        sa.Column("total_cases", sa.Integer, nullable=False, default=0),
        sa.Column("passed_cases", sa.Integer, nullable=False, default=0),
        sa.Column("failed_cases", sa.Integer, nullable=False, default=0),
        sa.Column("pass_rate", sa.Float, nullable=False, default=0.0),
        sa.Column("aggregate_latency_ms", sa.Integer, nullable=False, default=0),
        sa.Column("metrics_json", sa.JSON, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_eval_runs_project", "evaluation_runs", ["project_id"])

    op.create_table(
        "case_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_key", sa.String(64), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("validation_status", sa.String(32), nullable=False),
        sa.Column("assertion_details_json", sa.JSON, nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False, default=0),
        sa.Column("retry_count", sa.Integer, nullable=False, default=0),
        sa.Column("prompt_tokens", sa.Integer),
        sa.Column("completion_tokens", sa.Integer),
        sa.Column("safe_evidence_summary", sa.String(500)),
    )

    op.create_table(
        "model_call_traces",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_result_id", sa.String(36), sa.ForeignKey("case_results.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_name", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(64), nullable=False),
        sa.Column("error_class", sa.String(128)),
        sa.Column("retry_decision", sa.String(64), nullable=False),
        sa.Column("prompt_tokens", sa.Integer),
        sa.Column("completion_tokens", sa.Integer),
    )


def downgrade() -> None:
    op.drop_table("model_call_traces")
    op.drop_table("case_results")
    op.drop_index("ix_eval_runs_project", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
    op.drop_table("test_cases")
    op.drop_table("test_suites")
    op.drop_index("ix_prompt_versions_project", table_name="prompt_versions")
    op.drop_table("prompt_versions")
    op.drop_table("projects")
