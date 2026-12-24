"""Create market_replay_* and personal_replay_* tables for M2.4.4 Historical Replay & Recovery.

Revision ID: 0021_historical_replay
Revises: 0020_window_scheduler
Create Date: 2026-12-13 13:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_historical_replay"
down_revision: str | None = "0020_window_scheduler"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_job_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("reproducibility_mode", sa.String(length=24), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=True),
        sa.Column("exchange", sa.String(length=32), nullable=True),
        sa.Column("instrument_id", sa.String(length=128), nullable=True),
        sa.Column("sector", sa.String(length=128), nullable=True),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("start_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("calculation_versions", sa.JSON(), nullable=False),
        sa.Column("resource_limits", sa.JSON(), nullable=False),
        sa.Column("promotion_status", sa.String(length=24), nullable=False, server_default="NOT_PROMOTED"),
        sa.Column("operator", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("reason", sa.String(length=255), nullable=False, server_default="historical_replay"),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("replay_id", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["state", "market", "timeframe"])


def _create_checkpoint_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("checkpoint_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("source_stream_or_table", sa.String(length=128), nullable=False),
        sa.Column("last_event_id", sa.String(length=128), nullable=True),
        sa.Column("last_event_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ordering_key", sa.String(length=255), nullable=True),
        sa.Column("current_stage", sa.String(length=64), nullable=True),
        sa.Column("window_position", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_stage_ids", sa.JSON(), nullable=False),
        sa.Column("calculation_versions", sa.JSON(), nullable=False),
        sa.Column("configuration_version", sa.String(length=16), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("checkpoint_id", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["replay_id"])


def upgrade() -> None:
    _create_job_table("market_replay_jobs", "uq_market_replay_jobs_replay_id", "ix_market_replay_jobs_state_market")
    _create_job_table("personal_replay_jobs", "uq_personal_replay_jobs_replay_id", "ix_personal_replay_jobs_state_market")
    _create_checkpoint_table("market_replay_checkpoints", "uq_market_replay_checkpoints_chk_id", "ix_market_replay_checkpoints_replay_id")
    _create_checkpoint_table("personal_replay_checkpoints", "uq_personal_replay_checkpoints_chk_id", "ix_personal_replay_checkpoints_replay_id")

    op.create_table(
        "market_replay_partitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("partition_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("partition_key", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("instrument_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("partition_id", name="uq_market_replay_partitions_pid"),
        sa.UniqueConstraint("replay_id", "partition_key", name="uq_market_replay_partition"),
    )

    op.create_table(
        "market_replay_results",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("result_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("pipeline_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("correlation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("instrument_id", sa.String(length=128), nullable=True),
        sa.Column("sector", sa.String(length=128), nullable=True),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("calculation_versions", sa.JSON(), nullable=False),
        sa.Column("outputs", sa.JSON(), nullable=False),
        sa.Column("promotion_status", sa.String(length=24), nullable=False, server_default="NOT_PROMOTED"),
        sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("promoted_by", sa.String(length=64), nullable=True),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("result_id", name="uq_market_replay_results_rid"),
        sa.UniqueConstraint("replay_id", "event_id", name="uq_market_replay_result_event"),
    )
    op.create_index("ix_market_replay_results_replay_id", "market_replay_results", ["replay_id"])

    op.create_table(
        "market_replay_comparisons",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("comparison_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("exact_matches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("numerically_equivalent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("differences", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("missing_outputs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("additional_outputs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("non_reproducible_stages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tolerance", sa.Float(), nullable=False, server_default="0.0001"),
        sa.Column("summary_explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("comparison_id", name="uq_market_replay_comparisons_cid"),
    )
    op.create_index("ix_market_replay_comparisons_replay_id", "market_replay_comparisons", ["replay_id"])

    op.create_table(
        "market_replay_audit_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("audit_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("replay_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("previous_state", sa.String(length=32), nullable=True),
        sa.Column("new_state", sa.String(length=32), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("audit_id", name="uq_market_replay_audit_aid"),
    )
    op.create_index("ix_market_replay_audit_replay_id", "market_replay_audit_history", ["replay_id"])


def downgrade() -> None:
    op.drop_index("ix_market_replay_audit_replay_id", table_name="market_replay_audit_history")
    op.drop_table("market_replay_audit_history")
    op.drop_index("ix_market_replay_comparisons_replay_id", table_name="market_replay_comparisons")
    op.drop_table("market_replay_comparisons")
    op.drop_index("ix_market_replay_results_replay_id", table_name="market_replay_results")
    op.drop_table("market_replay_results")
    op.drop_table("market_replay_partitions")
    op.drop_index("ix_personal_replay_checkpoints_replay_id", table_name="personal_replay_checkpoints")
    op.drop_table("personal_replay_checkpoints")
    op.drop_index("ix_market_replay_checkpoints_replay_id", table_name="market_replay_checkpoints")
    op.drop_table("market_replay_checkpoints")
    op.drop_index("ix_personal_replay_jobs_state_market", table_name="personal_replay_jobs")
    op.drop_table("personal_replay_jobs")
    op.drop_index("ix_market_replay_jobs_state_market", table_name="market_replay_jobs")
    op.drop_table("market_replay_jobs")
