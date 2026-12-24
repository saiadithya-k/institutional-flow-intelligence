"""Create market_processing_windows, checkpoints, rebuild history, scheduler jobs, and personal tables.

Revision ID: 0020_window_scheduler
Revises: 0019_event_backbone
Create Date: 2026-12-13 13:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_window_scheduler"
down_revision: str | None = "0019_event_backbone"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_win_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("window_id", sa.String(length=255), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("scope_key", sa.String(length=128), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("current_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("late_event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rebuild_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completeness_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("is_provisional", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.4.3"),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("window_id", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["state", "market", "timeframe"])


def _create_chk_table(table_name: str, uq_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("window_id", sa.String(length=255), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("last_event_id", sa.String(length=128), nullable=False),
        sa.Column("last_event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("watermark", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("window_id", name=uq_name),
    )


def upgrade() -> None:
    _create_win_table("market_processing_windows", "uq_mkt_proc_win_id", "ix_mkt_proc_win_state")
    _create_win_table("personal_processing_windows", "uq_p_mkt_proc_win_id", "ix_p_mkt_proc_win_state")
    _create_chk_table("market_window_checkpoints", "uq_mkt_win_chk_wid")
    _create_chk_table("personal_window_checkpoints", "uq_p_mkt_win_chk_wid")

    op.create_table(
        "market_window_rebuild_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("window_id", sa.String(length=255), nullable=False),
        sa.Column("trigger_event_id", sa.String(length=128), nullable=False),
        sa.Column("previous_version", sa.Integer(), nullable=False),
        sa.Column("new_version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_win_reb_wid", "market_window_rebuild_history", ["window_id", "requested_at"])

    op.create_table(
        "market_scheduler_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("job_id", sa.String(length=255), nullable=False),
        sa.Column("window_id", sa.String(length=255), nullable=False),
        sa.Column("pipeline_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_final_pass", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("job_id", name="uq_mkt_sched_job_id"),
    )


def downgrade() -> None:
    op.drop_table("market_scheduler_jobs")
    op.drop_table("market_window_rebuild_history")
    op.drop_table("personal_window_checkpoints")
    op.drop_table("market_window_checkpoints")
    op.drop_table("personal_processing_windows")
    op.drop_table("market_processing_windows")
