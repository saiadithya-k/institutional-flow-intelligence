"""Create TimescaleDB hypertables for market_candles and market_trades.

Revision ID: 0002_market_data_timeseries
Revises: 0001_instrument_master
Create Date: 2026-12-10 14:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_market_data_timeseries"
down_revision: Union[str, Sequence[str], None] = "0001_instrument_master"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create market_candles and market_trades tables and convert to TimescaleDB hypertables."""
    op.create_table(
        "market_candles",
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("high", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("low", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("close", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("base_volume", sa.Numeric(precision=28, scale=10), nullable=False),
        sa.Column("quote_volume", sa.Numeric(precision=28, scale=10), nullable=False),
        sa.Column("trade_count", sa.Integer(), nullable=False),
        sa.Column(
            "taker_buy_base_volume", sa.Numeric(precision=28, scale=10), nullable=True
        ),
        sa.Column(
            "taker_buy_quote_volume", sa.Numeric(precision=28, scale=10), nullable=True
        ),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("original_symbol", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("instrument_id", "timeframe", "open_time"),
    )
    op.create_index(
        "ix_market_candles_inst_tf_time",
        "market_candles",
        ["instrument_id", "timeframe", "open_time"],
        unique=False,
    )
    op.create_index(
        "ix_market_candles_provider_time",
        "market_candles",
        ["provider_code", "open_time"],
        unique=False,
    )
    op.execute(
        "SELECT create_hypertable('market_candles', 'open_time', if_not_exists => TRUE);"
    )

    op.create_table(
        "market_trades",
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("trade_kind", sa.String(length=16), nullable=False),
        sa.Column("exchange_trade_id", sa.BigInteger(), nullable=False),
        sa.Column("exchange_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trade_price", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("trade_quantity", sa.Numeric(precision=28, scale=10), nullable=False),
        sa.Column("quote_quantity", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("is_buyer_maker", sa.Boolean(), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("original_symbol", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint(
            "instrument_id", "trade_kind", "exchange_trade_id", "exchange_timestamp"
        ),
    )
    op.create_index(
        "ix_market_trades_inst_kind_time",
        "market_trades",
        ["instrument_id", "trade_kind", "exchange_timestamp"],
        unique=False,
    )
    op.create_index(
        "ix_market_trades_provider_time",
        "market_trades",
        ["provider_code", "exchange_timestamp"],
        unique=False,
    )
    op.execute(
        "SELECT create_hypertable('market_trades', 'exchange_timestamp', if_not_exists => TRUE);"
    )


def downgrade() -> None:
    """Drop market_trades and market_candles tables."""
    op.drop_index("ix_market_trades_provider_time", table_name="market_trades")
    op.drop_index("ix_market_trades_inst_kind_time", table_name="market_trades")
    op.drop_table("market_trades")

    op.drop_index("ix_market_candles_provider_time", table_name="market_candles")
    op.drop_index("ix_market_candles_inst_tf_time", table_name="market_candles")
    op.drop_table("market_candles")

