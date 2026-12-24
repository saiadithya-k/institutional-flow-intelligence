"""Create sector classification and sector/market aggregation tables.

Revision ID: 0015_sec_mkt_agg
Revises: 0014_mtf_confirmation
Create Date: 2026-12-13 03:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_sec_mkt_agg"
down_revision: str | None = "0014_mtf_confirmation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_sector_table(table_name: str, uq_name: str, mkt_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("aggregation_key", sa.String(length=255), nullable=False),
        sa.Column("sector_id", sa.String(length=64), nullable=False),
        sa.Column("sector_name", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("evaluation_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("weighting_mode", sa.String(length=24), nullable=False),
        sa.Column("sector_buying_strength", sa.Float(), nullable=False),
        sa.Column("sector_selling_strength", sa.Float(), nullable=False),
        sa.Column("sector_net_directional_bias", sa.Float(), nullable=False),
        sa.Column("sector_activity_intensity", sa.Float(), nullable=False),
        sa.Column("sector_evidence_confidence", sa.Float(), nullable=False),
        sa.Column("sector_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("breadth_metrics", sa.JSON(), nullable=False),
        sa.Column("concentration_metrics", sa.JSON(), nullable=False),
        sa.Column("eligible_company_count", sa.Integer(), nullable=False),
        sa.Column("eligible_company_coverage", sa.Float(), nullable=False),
        sa.Column("classification_coverage", sa.Float(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.6"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("aggregation_key", name=uq_name),
    )
    op.create_index(mkt_idx, table_name, ["market", "timeframe", "evaluation_cutoff"])


def _create_market_table(table_name: str, uq_name: str, mkt_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("aggregation_key", sa.String(length=255), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("evaluation_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("weighting_mode", sa.String(length=24), nullable=False),
        sa.Column("market_buying_strength", sa.Float(), nullable=False),
        sa.Column("market_selling_strength", sa.Float(), nullable=False),
        sa.Column("market_net_directional_bias", sa.Float(), nullable=False),
        sa.Column("market_activity_intensity", sa.Float(), nullable=False),
        sa.Column("market_evidence_confidence", sa.Float(), nullable=False),
        sa.Column("market_confirmation_strength", sa.Float(), nullable=False),
        sa.Column("breadth_metrics", sa.JSON(), nullable=False),
        sa.Column("concentration_metrics", sa.JSON(), nullable=False),
        sa.Column("eligible_sector_count", sa.Integer(), nullable=False),
        sa.Column("data_coverage", sa.Float(), nullable=False),
        sa.Column("classification_coverage", sa.Float(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.6"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("aggregation_key", name=uq_name),
    )
    op.create_index(mkt_idx, table_name, ["market", "timeframe", "evaluation_cutoff"])


def upgrade() -> None:
    op.create_table(
        "market_sector_classifications",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("sector_id", sa.String(length=64), nullable=False),
        sa.Column("sector_name", sa.String(length=128), nullable=False),
        sa.Column("classification_source", sa.String(length=64), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_market_sector_classifications_instrument_id", "market_sector_classifications", ["instrument_id"])
    op.create_index("ix_sector_cls_inst_mkt", "market_sector_classifications", ["provider_instrument_key", "market", "effective_from"])
    op.create_index("ix_sector_cls_sector_mkt", "market_sector_classifications", ["sector_id", "market"])

    _create_sector_table("market_sector_aggregations", "uq_sec_agg_key", "ix_sec_agg_mkt_tf")
    _create_sector_table("personal_sector_aggregations", "uq_p_sec_agg_key", "ix_p_sec_agg_mkt_tf")
    _create_market_table("market_market_aggregations", "uq_mkt_agg_key", "ix_mkt_agg_mkt_tf")
    _create_market_table("personal_market_aggregations", "uq_p_mkt_agg_key", "ix_p_mkt_agg_mkt_tf")

    op.create_table(
        "market_aggregation_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("aggregation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("aggregation_level", sa.String(length=16), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("sector_id", sa.String(length=64), nullable=True),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("net_directional_bias", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_market_aggregation_history_aggregation_id", "market_aggregation_history", ["aggregation_id"])
    op.create_index("ix_agg_hist_mkt_tf", "market_aggregation_history", ["market", "timeframe", "recorded_at"])


def downgrade() -> None:
    op.drop_table("market_aggregation_history")
    op.drop_table("personal_market_aggregations")
    op.drop_table("market_market_aggregations")
    op.drop_table("personal_sector_aggregations")
    op.drop_table("market_sector_aggregations")
    op.drop_table("market_sector_classifications")
