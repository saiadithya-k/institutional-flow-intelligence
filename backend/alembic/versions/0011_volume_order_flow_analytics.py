"""Create market_flow_aggregates, personal_market_flow_aggregates, cvd_state, and baselines.

Revision ID: 0011_volume_order_flow_analytics
Revises: 0010_trade_flow_classification
Create Date: 2026-12-12 20:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_volume_order_flow_analytics"
down_revision: str | None = "0010_trade_flow_classification"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_agg_table(table_name: str, uq_name: str, idx_name: str) -> None:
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
        sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.2"),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_trade_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("buy_trade_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sell_trade_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unknown_trade_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_quantity", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("classified_quantity", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("buy_quantity", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("sell_quantity", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("unknown_quantity", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("total_trade_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("buy_trade_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("sell_trade_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("unknown_trade_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("volume_delta", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("trade_value_delta", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("volume_imbalance", sa.Numeric(12, 6), nullable=True),
        sa.Column("trade_value_imbalance", sa.Numeric(12, 6), nullable=True),
        sa.Column("unknown_ratio", sa.Numeric(12, 6), nullable=True),
        sa.Column("cvd_volume", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("cvd_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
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
    op.create_index(idx_name, table_name, ["provider_instrument_key", "timeframe", "window_start"])


def upgrade() -> None:
    _create_agg_table("market_flow_aggregates", "uq_mf_agg_identity", "ix_mf_agg_key_tf_start")
    _create_agg_table("personal_market_flow_aggregates", "uq_p_mf_agg_identity", "ix_p_mf_agg_key_tf_start")

    op.create_table(
        "market_flow_cvd_state",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("reset_policy", sa.String(length=24), nullable=False),
        sa.Column("session_key", sa.String(length=32), nullable=True),
        sa.Column("cvd_volume", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("cvd_value", sa.Numeric(28, 10), nullable=False, server_default="0"),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.2"),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "reset_policy",
            name="uq_mf_cvd_identity",
        ),
    )

    op.create_table(
        "market_flow_volume_baselines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("as_of_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("baseline_avg_volume", sa.Numeric(28, 10), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "provider_code",
            "provider_instrument_key",
            "timeframe",
            "as_of_window_start",
            name="uq_mf_baseline_identity",
        ),
    )


def downgrade() -> None:
    op.drop_table("market_flow_volume_baselines")
    op.drop_table("market_flow_cvd_state")
    op.drop_index("ix_p_mf_agg_key_tf_start", table_name="personal_market_flow_aggregates")
    op.drop_index("ix_personal_market_flow_aggregates_instrument_id", table_name="personal_market_flow_aggregates")
    op.drop_table("personal_market_flow_aggregates")
    op.drop_index("ix_mf_agg_key_tf_start", table_name="market_flow_aggregates")
    op.drop_index("ix_market_flow_aggregates_instrument_id", table_name="market_flow_aggregates")
    op.drop_table("market_flow_aggregates")
