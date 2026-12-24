"""Create macroeconomic series, observations, revisions, and sync runs tables.

Revision ID: 0004_macro_fred
Revises: 0003_fx_reference_rates
Create Date: 2026-12-10 14:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_macro_fred"
down_revision: Union[str, Sequence[str], None] = "0003_fx_reference_rates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create macro_series, macro_observations, macro_observation_revisions, and macro_sync_runs."""
    op.create_table(
        "macro_series",
        sa.Column("series_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("frequency", sa.String(length=64), nullable=False),
        sa.Column("frequency_short", sa.String(length=16), nullable=False),
        sa.Column("units", sa.String(length=128), nullable=False),
        sa.Column("units_short", sa.String(length=32), nullable=False),
        sa.Column("seasonal_adjustment", sa.String(length=128), nullable=False),
        sa.Column("seasonal_adjustment_short", sa.String(length=16), nullable=False),
        sa.Column("observation_start", sa.Date(), nullable=True),
        sa.Column("observation_end", sa.Date(), nullable=True),
        sa.Column("popularity", sa.Integer(), nullable=True),
        sa.Column("provider_last_updated", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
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
        sa.PrimaryKeyConstraint("series_id"),
    )
    op.create_index(op.f("ix_macro_series_active"), "macro_series", ["active"], unique=False)

    op.create_table(
        "macro_observations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.String(length=64), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("is_missing", sa.Boolean(), nullable=False),
        sa.Column("realtime_start", sa.Date(), nullable=False),
        sa.Column("realtime_end", sa.Date(), nullable=False),
        sa.Column("units", sa.String(length=128), nullable=False),
        sa.Column("frequency", sa.String(length=64), nullable=False),
        sa.Column("transformation", sa.String(length=32), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("ingestion_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider_metadata", sa.JSON(), nullable=False),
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
        sa.ForeignKeyConstraint(["series_id"], ["macro_series.series_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "series_id",
            "observation_date",
            "realtime_start",
            "realtime_end",
            "transformation",
            name="uq_macro_obs_series_date_rt",
        ),
    )
    op.create_index("ix_macro_obs_series_date", "macro_observations", ["series_id", "observation_date"], unique=False)
    op.create_index(op.f("ix_macro_observations_observation_date"), "macro_observations", ["observation_date"], unique=False)
    op.create_index(op.f("ix_macro_observations_series_id"), "macro_observations", ["series_id"], unique=False)

    op.create_table(
        "macro_observation_revisions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.String(length=64), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("previous_value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("new_value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("previous_is_missing", sa.Boolean(), nullable=False),
        sa.Column("new_is_missing", sa.Boolean(), nullable=False),
        sa.Column("realtime_start", sa.Date(), nullable=False),
        sa.Column("realtime_end", sa.Date(), nullable=False),
        sa.Column("vintage_date", sa.Date(), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["macro_series.series_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_macro_rev_series_date", "macro_observation_revisions", ["series_id", "observation_date"], unique=False)
    op.create_index(op.f("ix_macro_observation_revisions_series_id"), "macro_observation_revisions", ["series_id"], unique=False)

    op.create_table(
        "macro_sync_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("series_id", sa.String(length=64), nullable=True),
        sa.Column("series_ids", sa.JSON(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("records_received", sa.Integer(), nullable=False),
        sa.Column("records_inserted", sa.Integer(), nullable=False),
        sa.Column("records_updated", sa.Integer(), nullable=False),
        sa.Column("records_rejected", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_macro_sync_runs_provider_code"), "macro_sync_runs", ["provider_code"], unique=False)
    op.create_index(op.f("ix_macro_sync_runs_series_id"), "macro_sync_runs", ["series_id"], unique=False)
    op.create_index(op.f("ix_macro_sync_runs_status"), "macro_sync_runs", ["status"], unique=False)


def downgrade() -> None:
    """Drop macro tables."""
    op.drop_index(op.f("ix_macro_sync_runs_status"), table_name="macro_sync_runs")
    op.drop_index(op.f("ix_macro_sync_runs_series_id"), table_name="macro_sync_runs")
    op.drop_index(op.f("ix_macro_sync_runs_provider_code"), table_name="macro_sync_runs")
    op.drop_table("macro_sync_runs")

    op.drop_index(op.f("ix_macro_observation_revisions_series_id"), table_name="macro_observation_revisions")
    op.drop_index("ix_macro_rev_series_date", table_name="macro_observation_revisions")
    op.drop_table("macro_observation_revisions")

    op.drop_index(op.f("ix_macro_observations_series_id"), table_name="macro_observations")
    op.drop_index(op.f("ix_macro_observations_observation_date"), table_name="macro_observations")
    op.drop_index("ix_macro_obs_series_date", table_name="macro_observations")
    op.drop_table("macro_observations")

    op.drop_index(op.f("ix_macro_series_active"), table_name="macro_series")
    op.drop_table("macro_series")

