"""Create leaderboard snapshot, entry, history, and personal isolation tables.

Revision ID: 0016_flow_leaderboards
Revises: 0015_sec_mkt_agg
Create Date: 2026-12-13 04:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_flow_leaderboards"
down_revision: str | None = "0015_sec_mkt_agg"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_snap_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("leaderboard_id", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("top_n", sa.Integer(), nullable=False),
        sa.Column("evaluation_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("total_candidates", sa.Integer(), nullable=False),
        sa.Column("eligible_candidates", sa.Integer(), nullable=False),
        sa.Column("excluded_candidates_count", sa.Integer(), nullable=False),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.7"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("leaderboard_id", "evaluation_cutoff", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["category", "market", "timeframe"])


def _create_entry_table(table_name: str, idx_snap: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("leaderboard_id", sa.String(length=128), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("raw_rank", sa.Integer(), nullable=False),
        sa.Column("previous_rank", sa.Integer(), nullable=True),
        sa.Column("rank_movement", sa.Integer(), nullable=True),
        sa.Column("ranking_score", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("data_coverage", sa.Float(), nullable=False),
        sa.Column("component_metrics", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
    )
    op.create_index(idx_snap, table_name, ["snapshot_id", "rank"])


def upgrade() -> None:
    _create_snap_table("market_flow_leaderboard_snapshots", "uq_lb_snap_id_cutoff", "ix_lb_snap_cat_mkt")
    _create_snap_table("personal_flow_leaderboard_snapshots", "uq_p_lb_snap_id_cutoff", "ix_p_lb_snap_cat_mkt")
    _create_entry_table("market_flow_leaderboard_entries", "ix_lb_entry_snap_rank")
    op.create_index("ix_lb_entry_entity", "market_flow_leaderboard_entries", ["entity_id", "market"])
    _create_entry_table("personal_flow_leaderboard_entries", "ix_p_lb_entry_snap_rank")

    op.create_table(
        "market_flow_leaderboard_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("snapshot_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("leaderboard_id", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("eligible_candidates", sa.Integer(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_market_flow_leaderboard_history_snapshot_id", "market_flow_leaderboard_history", ["snapshot_id"])
    op.create_index("ix_lb_hist_id_time", "market_flow_leaderboard_history", ["leaderboard_id", "recorded_at"])


def downgrade() -> None:
    op.drop_table("market_flow_leaderboard_history")
    op.drop_table("personal_flow_leaderboard_entries")
    op.drop_table("market_flow_leaderboard_entries")
    op.drop_table("personal_flow_leaderboard_snapshots")
    op.drop_table("market_flow_leaderboard_snapshots")
