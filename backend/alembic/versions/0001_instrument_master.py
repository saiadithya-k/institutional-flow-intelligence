"""Create instrument master reference tables.

Revision ID: 0001_instrument_master
Revises:
Create Date: 2026-12-10 02:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0001_instrument_master"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create exchanges, instruments, provider_instrument_mappings, and instrument_discovery_runs."""
    op.create_table(
        "exchanges",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("exchange_name", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("country", sa.String(length=32), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exchange_code"),
    )
    op.create_index(op.f("ix_exchanges_exchange_code"), "exchanges", ["exchange_code"], unique=True)
    op.create_index(op.f("ix_exchanges_market"), "exchanges", ["market"], unique=False)

    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("exchange_id", sa.Integer(), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("asset_class", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("trading_symbol", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=True),
        sa.Column("isin", sa.String(length=12), nullable=True),
        sa.Column("exchange_instrument_id", sa.String(length=128), nullable=True),
        sa.Column("base_asset", sa.String(length=32), nullable=True),
        sa.Column("quote_asset", sa.String(length=32), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("lot_size", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("tick_size", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("contract_multiplier", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["exchange_id"], ["exchanges.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exchange_id",
            "symbol",
            "asset_class",
            name="uq_instruments_exchange_symbol_asset_class",
        ),
    )
    op.create_index(op.f("ix_instruments_asset_class"), "instruments", ["asset_class"], unique=False)
    op.create_index(op.f("ix_instruments_exchange_id"), "instruments", ["exchange_id"], unique=False)
    op.create_index("ix_instruments_exchange_symbol", "instruments", ["exchange_id", "symbol"], unique=False)
    op.create_index(op.f("ix_instruments_market"), "instruments", ["market"], unique=False)
    op.create_index("ix_instruments_market_status", "instruments", ["market", "status"], unique=False)
    op.create_index(op.f("ix_instruments_status"), "instruments", ["status"], unique=False)
    op.create_index(op.f("ix_instruments_symbol"), "instruments", ["symbol"], unique=False)
    op.create_index(
        "uq_instruments_exchange_ext_id",
        "instruments",
        ["exchange_id", "exchange_instrument_id"],
        unique=True,
        postgresql_where=sa.text("exchange_instrument_id IS NOT NULL"),
    )
    op.create_index(
        "uq_instruments_exchange_isin_asset",
        "instruments",
        ["exchange_id", "isin", "asset_class"],
        unique=True,
        postgresql_where=sa.text("isin IS NOT NULL"),
    )

    op.create_table(
        "provider_instrument_mappings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("provider_instrument_id", sa.String(length=128), nullable=False),
        sa.Column("provider_symbol", sa.String(length=128), nullable=False),
        sa.Column("provider_metadata", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_provider_instrument_mappings_instrument_id"),
        "provider_instrument_mappings",
        ["instrument_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_instrument_mappings_provider_code"),
        "provider_instrument_mappings",
        ["provider_code"],
        unique=False,
    )
    op.create_index(
        "uq_provider_mapping_active_ext",
        "provider_instrument_mappings",
        ["provider_code", "provider_instrument_id"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )
    op.create_index(
        "uq_provider_mapping_active_inst",
        "provider_instrument_mappings",
        ["instrument_id", "provider_code"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    op.create_table(
        "instrument_discovery_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("instruments_discovered", sa.Integer(), nullable=False),
        sa.Column("instruments_created", sa.Integer(), nullable=False),
        sa.Column("instruments_updated", sa.Integer(), nullable=False),
        sa.Column("instruments_rejected", sa.Integer(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_instrument_discovery_runs_exchange_code"),
        "instrument_discovery_runs",
        ["exchange_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_instrument_discovery_runs_market"),
        "instrument_discovery_runs",
        ["market"],
        unique=False,
    )
    op.create_index(
        op.f("ix_instrument_discovery_runs_provider_code"),
        "instrument_discovery_runs",
        ["provider_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_instrument_discovery_runs_status"),
        "instrument_discovery_runs",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    """Drop instrument master reference tables."""
    op.drop_index(op.f("ix_instrument_discovery_runs_status"), table_name="instrument_discovery_runs")
    op.drop_index(op.f("ix_instrument_discovery_runs_provider_code"), table_name="instrument_discovery_runs")
    op.drop_index(op.f("ix_instrument_discovery_runs_market"), table_name="instrument_discovery_runs")
    op.drop_index(op.f("ix_instrument_discovery_runs_exchange_code"), table_name="instrument_discovery_runs")
    op.drop_table("instrument_discovery_runs")

    op.drop_index("uq_provider_mapping_active_inst", table_name="provider_instrument_mappings")
    op.drop_index("uq_provider_mapping_active_ext", table_name="provider_instrument_mappings")
    op.drop_index(op.f("ix_provider_instrument_mappings_provider_code"), table_name="provider_instrument_mappings")
    op.drop_index(op.f("ix_provider_instrument_mappings_instrument_id"), table_name="provider_instrument_mappings")
    op.drop_table("provider_instrument_mappings")

    op.drop_index("uq_instruments_exchange_isin_asset", table_name="instruments")
    op.drop_index("uq_instruments_exchange_ext_id", table_name="instruments")
    op.drop_index(op.f("ix_instruments_symbol"), table_name="instruments")
    op.drop_index(op.f("ix_instruments_status"), table_name="instruments")
    op.drop_index("ix_instruments_market_status", table_name="instruments")
    op.drop_index(op.f("ix_instruments_market"), table_name="instruments")
    op.drop_index("ix_instruments_exchange_symbol", table_name="instruments")
    op.drop_index(op.f("ix_instruments_exchange_id"), table_name="instruments")
    op.drop_index(op.f("ix_instruments_asset_class"), table_name="instruments")
    op.drop_table("instruments")

    op.drop_index(op.f("ix_exchanges_market"), table_name="exchanges")
    op.drop_index(op.f("ix_exchanges_exchange_code"), table_name="exchanges")
    op.drop_table("exchanges")

