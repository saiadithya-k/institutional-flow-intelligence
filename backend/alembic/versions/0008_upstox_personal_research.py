"""Create isolated personal research market data tables for Upstox.

Revision ID: 0008_upstox_personal_research
Revises: 0007_provider_entitlements
Create Date: 2026-12-12 04:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_upstox_personal_research"
down_revision: str | None = "0007_provider_entitlements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "personal_market_candles",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("open_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange_timestamp_ist", sa.String(length=64), nullable=False),
        sa.Column("open", sa.Numeric(20, 6), nullable=False),
        sa.Column("high", sa.Numeric(20, 6), nullable=False),
        sa.Column("low", sa.Numeric(20, 6), nullable=False),
        sa.Column("close", sa.Numeric(20, 6), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("open_interest", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("feed_mode", sa.String(length=32), nullable=False, server_default="historical_v3"),
        sa.Column(
            "data_classification",
            sa.String(length=32),
            nullable=False,
            server_default="PERSONAL_RESTRICTED",
        ),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column(
            "received_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "instrument_id",
            "provider_code",
            "timeframe",
            "open_time_utc",
            name="uq_personal_candles_identity",
        ),
    )
    op.create_index("ix_personal_market_candles_instrument_id", "personal_market_candles", ["instrument_id"])
    op.create_index(
        "ix_personal_candles_key_time",
        "personal_market_candles",
        ["provider_instrument_key", "timeframe", "open_time_utc"],
    )

    op.create_table(
        "personal_market_quotes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("feed_mode", sa.String(length=32), nullable=False),
        sa.Column("ltp", sa.Numeric(20, 6), nullable=True),
        sa.Column("close_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("atp", sa.Numeric(20, 6), nullable=True),
        sa.Column("volume_traded_today", sa.BigInteger(), nullable=True),
        sa.Column("open_interest", sa.Numeric(20, 4), nullable=True),
        sa.Column("implied_volatility", sa.Numeric(12, 6), nullable=True),
        sa.Column("option_greeks", sa.JSON(), nullable=True),
        sa.Column("source_timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange_timestamp_ist", sa.String(length=64), nullable=False),
        sa.Column(
            "received_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "data_classification",
            sa.String(length=32),
            nullable=False,
            server_default="PERSONAL_RESTRICTED",
        ),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_personal_market_quotes_instrument_id", "personal_market_quotes", ["instrument_id"])
    op.create_index(
        "ix_personal_quotes_key_time",
        "personal_market_quotes",
        ["provider_instrument_key", "source_timestamp_utc"],
    )

    op.create_table(
        "personal_depth_snapshots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("feed_mode", sa.String(length=32), nullable=False),
        sa.Column("depth_levels", sa.JSON(), nullable=False),
        sa.Column("total_buy_quantity", sa.Numeric(20, 4), nullable=True),
        sa.Column("total_sell_quantity", sa.Numeric(20, 4), nullable=True),
        sa.Column("source_timestamp_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange_timestamp_ist", sa.String(length=64), nullable=False),
        sa.Column(
            "received_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "data_classification",
            sa.String(length=32),
            nullable=False,
            server_default="PERSONAL_RESTRICTED",
        ),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_personal_depth_snapshots_instrument_id", "personal_depth_snapshots", ["instrument_id"])
    op.create_index(
        "ix_personal_depth_key_time",
        "personal_depth_snapshots",
        ["provider_instrument_key", "source_timestamp_utc"],
    )

    op.create_table(
        "personal_ingestion_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column("run_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("records_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("gaps_detected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("personal_ingestion_runs")
    op.drop_index("ix_personal_depth_key_time", table_name="personal_depth_snapshots")
    op.drop_index("ix_personal_depth_snapshots_instrument_id", table_name="personal_depth_snapshots")
    op.drop_table("personal_depth_snapshots")
    op.drop_index("ix_personal_quotes_key_time", table_name="personal_market_quotes")
    op.drop_index("ix_personal_market_quotes_instrument_id", table_name="personal_market_quotes")
    op.drop_table("personal_market_quotes")
    op.drop_index("ix_personal_candles_key_time", table_name="personal_market_candles")
    op.drop_index("ix_personal_market_candles_instrument_id", table_name="personal_market_candles")
    op.drop_table("personal_market_candles")
