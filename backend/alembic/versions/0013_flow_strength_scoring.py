"""Create market_flow_strength_scores, personal_market_flow_strength_scores, and score history tables.

Revision ID: 0013_flow_strength_scoring
Revises: 0012_institutional_activity
Create Date: 2026-12-13 03:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_flow_strength_scoring"
down_revision: str | None = "0012_institutional_activity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_score_table(table_name: str, uq_name: str, inst_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("buying_strength", sa.Float(), nullable=False),
        sa.Column("selling_strength", sa.Float(), nullable=False),
        sa.Column("activity_intensity", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("net_directional_bias", sa.Float(), nullable=False),
        sa.Column("data_coverage", sa.Float(), nullable=False),
        sa.Column("buying_band", sa.String(length=24), nullable=False),
        sa.Column("selling_band", sa.String(length=24), nullable=False),
        sa.Column("activity_intensity_band", sa.String(length=24), nullable=False),
        sa.Column("confidence_band", sa.String(length=24), nullable=False),
        sa.Column("score_status", sa.String(length=32), nullable=False),
        sa.Column("component_values", sa.JSON(), nullable=False),
        sa.Column("component_weights", sa.JSON(), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.4"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "window_start",
            name=uq_name,
        ),
    )
    op.create_index(f"ix_{table_name}_instrument_id", table_name, ["instrument_id"])
    op.create_index(
        inst_idx,
        table_name,
        ["provider_instrument_key", "timeframe", "window_start"],
    )


def upgrade() -> None:
    _create_score_table(
        "market_flow_strength_scores",
        "uq_flow_strength_window",
        "ix_flow_strength_inst_tf",
    )
    op.create_index(
        "ix_flow_strength_market_tf",
        "market_flow_strength_scores",
        ["market", "timeframe", "window_start"],
    )
    _create_score_table(
        "personal_market_flow_strength_scores",
        "uq_p_flow_strength_window",
        "ix_p_flow_strength_inst_tf",
    )

    op.create_table(
        "market_flow_strength_score_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("score_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("buying_strength", sa.Float(), nullable=False),
        sa.Column("selling_strength", sa.Float(), nullable=False),
        sa.Column("activity_intensity", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("net_directional_bias", sa.Float(), nullable=False),
        sa.Column("score_status", sa.String(length=32), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_market_flow_strength_score_history_score_id",
        "market_flow_strength_score_history",
        ["score_id"],
    )
    op.create_index(
        "ix_flow_strength_hist_inst",
        "market_flow_strength_score_history",
        ["provider_instrument_key", "timeframe", "recorded_at"],
    )


def downgrade() -> None:
    op.drop_table("market_flow_strength_score_history")
    op.drop_table("personal_market_flow_strength_scores")
    op.drop_table("market_flow_strength_scores")
