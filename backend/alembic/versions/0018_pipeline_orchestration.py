"""Create market_pipeline_runs, stage runs, and personal isolation tables.

Revision ID: 0018_pipeline_orchestration
Revises: 0017_flow_signals
Create Date: 2026-12-13 04:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_pipeline_orchestration"
down_revision: str | None = "0017_flow_signals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_run_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("pipeline_name", sa.String(length=64), nullable=False),
        sa.Column("pipeline_definition_version", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("correlation_id", sa.String(length=128), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=True),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("evaluation_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("calculation_versions", sa.JSON(), nullable=False),
        sa.Column("source_watermarks", sa.JSON(), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["state", "market", "evaluation_cutoff"])


def _create_stage_table(table_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("pipeline_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("stage_name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("retry_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_category", sa.String(length=24), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("skip_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(idx_name, table_name, ["pipeline_run_id", "stage_name"])


def upgrade() -> None:
    _create_run_table("market_pipeline_runs", "uq_mkt_pipe_idem", "ix_mkt_pipe_state_mkt")
    _create_run_table("personal_pipeline_runs", "uq_p_mkt_pipe_idem", "ix_p_mkt_pipe_state_mkt")
    _create_stage_table("market_pipeline_stage_runs", "ix_mkt_stage_run_pid")
    _create_stage_table("personal_pipeline_stage_runs", "ix_p_mkt_stage_run_pid")


def downgrade() -> None:
    op.drop_table("personal_pipeline_stage_runs")
    op.drop_table("market_pipeline_stage_runs")
    op.drop_table("personal_pipeline_runs")
    op.drop_table("market_pipeline_runs")
