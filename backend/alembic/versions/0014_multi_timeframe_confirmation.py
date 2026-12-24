"""Create market_flow_confirmations, personal_market_flow_confirmations, and history tables.

Revision ID: 0014_multi_timeframe_confirmation
Revises: 0013_flow_strength_scoring
Create Date: 2026-12-13 03:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_mtf_confirmation"
down_revision: str | None = "0013_flow_strength_scoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_conf_table(table_name: str, uq_name: str, inst_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("confirmation_key", sa.String(length=255), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("evaluation_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("overall_direction", sa.String(length=24), nullable=False),
        sa.Column("confirmation_category", sa.String(length=48), nullable=False),
        sa.Column("buying_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("selling_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("overall_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("buy_agreement_pct", sa.Float(), nullable=False),
        sa.Column("sell_agreement_pct", sa.Float(), nullable=False),
        sa.Column("eligible_timeframe_count", sa.Integer(), nullable=False),
        sa.Column("missing_timeframe_count", sa.Integer(), nullable=False),
        sa.Column("unsupported_timeframe_count", sa.Integer(), nullable=False),
        sa.Column("lifecycle_status", sa.String(length=24), nullable=False),
        sa.Column("short_term_bias", sa.JSON(), nullable=False),
        sa.Column("medium_term_bias", sa.JSON(), nullable=False),
        sa.Column("long_term_bias", sa.JSON(), nullable=False),
        sa.Column("conflict_details", sa.JSON(), nullable=False),
        sa.Column("contributing_score_refs", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.5"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("confirmation_key", name=uq_name),
    )
    op.create_index(f"ix_{table_name}_instrument_id", table_name, ["instrument_id"])
    op.create_index(
        inst_idx,
        table_name,
        ["provider_instrument_key", "evaluation_cutoff"],
    )


def upgrade() -> None:
    _create_conf_table(
        "market_flow_confirmations",
        "uq_flow_conf_key",
        "ix_flow_conf_inst_cutoff",
    )
    op.create_index(
        "ix_flow_conf_market_cat",
        "market_flow_confirmations",
        ["market", "confirmation_category"],
    )
    _create_conf_table(
        "personal_market_flow_confirmations",
        "uq_p_flow_conf_key",
        "ix_p_flow_conf_inst_cutoff",
    )

    op.create_table(
        "market_flow_confirmation_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("confirmation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("overall_direction", sa.String(length=24), nullable=False),
        sa.Column("confirmation_category", sa.String(length=48), nullable=False),
        sa.Column("overall_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("lifecycle_status", sa.String(length=24), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_market_flow_confirmation_history_confirmation_id",
        "market_flow_confirmation_history",
        ["confirmation_id"],
    )
    op.create_index(
        "ix_flow_conf_hist_inst",
        "market_flow_confirmation_history",
        ["provider_instrument_key", "recorded_at"],
    )


def downgrade() -> None:
    op.drop_table("market_flow_confirmation_history")
    op.drop_table("personal_market_flow_confirmations")
    op.drop_table("market_flow_confirmations")
