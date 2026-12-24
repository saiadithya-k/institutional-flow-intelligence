"""Extend market_candles for multi-provider source identity and add market_quotes hypertable.

Revision ID: 0006_multi_provider_quotes
Revises: 0005_sec_edgar
Create Date: 2026-12-12 03:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_multi_provider_quotes"
down_revision: Union[str, Sequence[str], None] = "0005_sec_edgar"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add feed and entitlement_tier to market_candles; update PK; create market_quotes hypertable."""
    op.add_column(
        "market_candles",
        sa.Column("feed", sa.String(length=32), nullable=False, server_default="default"),
    )
    op.add_column(
        "market_candles",
        sa.Column(
            "entitlement_tier",
            sa.String(length=32),
            nullable=False,
            server_default="unknown",
        ),
    )
    op.drop_constraint("market_candles_pkey", "market_candles", type_="primary")
    op.create_primary_key(
        "market_candles_pkey",
        "market_candles",
        ["instrument_id", "timeframe", "open_time", "provider_code", "feed"],
    )

    op.create_table(
        "market_quotes",
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("feed", sa.String(length=32), nullable=False),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bid_price", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("ask_price", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("bid_size", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("ask_size", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("original_symbol", sa.String(length=64), nullable=False),
        sa.Column("entitlement_tier", sa.String(length=32), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint(
            "instrument_id", "provider_code", "feed", "source_timestamp"
        ),
    )
    op.create_index(
        "ix_market_quotes_inst_provider_time",
        "market_quotes",
        ["instrument_id", "provider_code", "source_timestamp"],
        unique=False,
    )
    op.execute(
        "SELECT create_hypertable('market_quotes', 'source_timestamp', if_not_exists => TRUE);"
    )


def downgrade() -> None:
    """Drop market_quotes and revert market_candles primary key."""
    op.drop_index("ix_market_quotes_inst_provider_time", table_name="market_quotes")
    op.drop_table("market_quotes")

    op.drop_constraint("market_candles_pkey", "market_candles", type_="primary")
    op.create_primary_key(
        "market_candles_pkey",
        "market_candles",
        ["instrument_id", "timeframe", "open_time"],
    )
    op.drop_column("market_candles", "entitlement_tier")
    op.drop_column("market_candles", "feed")
