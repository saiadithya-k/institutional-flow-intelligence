"""Create FX currency catalogue, reference rates hypertable, and sync runs.

Revision ID: 0003_fx_reference_rates
Revises: 0002_market_data_timeseries
Create Date: 2026-12-10 14:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_fx_reference_rates"
down_revision: Union[str, Sequence[str], None] = "0002_market_data_timeseries"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create fx_currencies, fx_reference_rates (hypertable), and fx_sync_runs."""
    op.create_table(
        "fx_currencies",
        sa.Column("currency_code", sa.String(length=16), nullable=False),
        sa.Column("currency_name", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=True),
        sa.Column("iso_numeric", sa.Integer(), nullable=True),
        sa.Column("currency_type", sa.String(length=32), nullable=True),
        sa.Column("decimal_digits", sa.Integer(), nullable=True),
        sa.Column("provider_metadata", sa.JSON(), nullable=False),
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
        sa.PrimaryKeyConstraint("currency_code"),
    )

    op.create_table(
        "fx_reference_rates",
        sa.Column("base_currency", sa.String(length=16), nullable=False),
        sa.Column("quote_currency", sa.String(length=16), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("source_mode", sa.String(length=64), nullable=False),
        sa.Column("rate", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("source_provider", sa.String(length=64), nullable=True),
        sa.Column("source_observation_date", sa.Date(), nullable=True),
        sa.Column("provider_metadata", sa.JSON(), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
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
        sa.PrimaryKeyConstraint(
            "base_currency",
            "quote_currency",
            "rate_date",
            "provider_code",
            "source_mode",
        ),
    )
    op.create_index(
        "ix_fx_rates_pair_date",
        "fx_reference_rates",
        ["base_currency", "quote_currency", "rate_date"],
        unique=False,
    )
    op.create_index(
        "ix_fx_rates_provider_mode_date",
        "fx_reference_rates",
        ["provider_code", "source_mode", "rate_date"],
        unique=False,
    )
    op.execute(
        "SELECT create_hypertable('fx_reference_rates', 'rate_date', "
        "chunk_time_interval => INTERVAL '365 days', if_not_exists => TRUE);"
    )

    op.create_table(
        "fx_sync_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("source_mode", sa.String(length=64), nullable=False),
        sa.Column("source_provider", sa.String(length=64), nullable=True),
        sa.Column("base_currency", sa.String(length=16), nullable=False),
        sa.Column("quote_currencies", sa.JSON(), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("rates_fetched", sa.Integer(), nullable=False),
        sa.Column("rates_inserted", sa.Integer(), nullable=False),
        sa.Column("rates_updated", sa.Integer(), nullable=False),
        sa.Column("rates_rejected", sa.Integer(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_fx_sync_runs_provider_code"), "fx_sync_runs", ["provider_code"], unique=False)
    op.create_index(op.f("ix_fx_sync_runs_source_mode"), "fx_sync_runs", ["source_mode"], unique=False)
    op.create_index(op.f("ix_fx_sync_runs_status"), "fx_sync_runs", ["status"], unique=False)


def downgrade() -> None:
    """Drop fx_sync_runs, fx_reference_rates, and fx_currencies."""
    op.drop_index(op.f("ix_fx_sync_runs_status"), table_name="fx_sync_runs")
    op.drop_index(op.f("ix_fx_sync_runs_source_mode"), table_name="fx_sync_runs")
    op.drop_index(op.f("ix_fx_sync_runs_provider_code"), table_name="fx_sync_runs")
    op.drop_table("fx_sync_runs")

    op.drop_index("ix_fx_rates_provider_mode_date", table_name="fx_reference_rates")
    op.drop_index("ix_fx_rates_pair_date", table_name="fx_reference_rates")
    op.drop_table("fx_reference_rates")

    op.drop_table("fx_currencies")

