"""Create trade_flow_observations and personal_trade_flow_observations tables.

Revision ID: 0010_trade_flow_classification
Revises: 0009_market_data_quality
Create Date: 2026-12-12 20:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_trade_flow_classification"
down_revision: str | None = "0009_market_data_quality"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_flow_table(table_name: str, constraint_name: str, key_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("trade_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("exchange_trade_id", sa.String(length=128), nullable=True),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trade_price", sa.Numeric(24, 10), nullable=False),
        sa.Column("trade_quantity", sa.Numeric(24, 10), nullable=False),
        sa.Column("trade_value", sa.Numeric(28, 10), nullable=False),
        sa.Column("signed_trade_value", sa.Numeric(28, 10), nullable=False),
        sa.Column("aggressor_side", sa.String(length=24), nullable=False),
        sa.Column("classification_method", sa.String(length=32), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("confidence_category", sa.String(length=16), nullable=False),
        sa.Column("bid_price_at_trade", sa.Numeric(24, 10), nullable=True),
        sa.Column("ask_price_at_trade", sa.Numeric(24, 10), nullable=True),
        sa.Column("quote_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("validation_status", sa.String(length=32), nullable=False, server_default="ACCEPTED"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("provenance_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider_code", "trade_fingerprint", name=constraint_name),
    )
    op.create_index(f"ix_{table_name}_instrument_id", table_name, ["instrument_id"])
    op.create_index(f"ix_{table_name}_aggressor_side", table_name, ["aggressor_side"])
    op.create_index(key_idx, table_name, ["provider_instrument_key", "source_timestamp"])


def upgrade() -> None:
    _create_flow_table(
        "trade_flow_observations",
        "uq_trade_flow_provider_fingerprint",
        "ix_trade_flow_key_time",
    )
    op.create_index(
        "ix_trade_flow_provider_time",
        "trade_flow_observations",
        ["provider_code", "source_timestamp"],
    )
    _create_flow_table(
        "personal_trade_flow_observations",
        "uq_personal_trade_flow_fingerprint",
        "ix_p_trade_flow_key_time",
    )


def downgrade() -> None:
    op.drop_index("ix_p_trade_flow_key_time", table_name="personal_trade_flow_observations")
    op.drop_index("ix_personal_trade_flow_observations_aggressor_side", table_name="personal_trade_flow_observations")
    op.drop_index("ix_personal_trade_flow_observations_instrument_id", table_name="personal_trade_flow_observations")
    op.drop_table("personal_trade_flow_observations")

    op.drop_index("ix_trade_flow_provider_time", table_name="trade_flow_observations")
    op.drop_index("ix_trade_flow_key_time", table_name="trade_flow_observations")
    op.drop_index("ix_trade_flow_observations_aggressor_side", table_name="trade_flow_observations")
    op.drop_index("ix_trade_flow_observations_instrument_id", table_name="trade_flow_observations")
    op.drop_table("trade_flow_observations")
