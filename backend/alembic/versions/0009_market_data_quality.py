"""Create personal_market_data_quality, rejections, and health tables.

Revision ID: 0009_market_data_quality
Revises: 0008_upstox_personal_research
Create Date: 2026-12-12 20:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_market_data_quality"
down_revision: str | None = "0008_upstox_personal_research"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "personal_market_data_quality",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("observation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=False),
        sa.Column("quality_band", sa.String(length=16), nullable=False),
        sa.Column("dimension_scores", sa.JSON(), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("session_state", sa.String(length=32), nullable=False),
        sa.Column(
            "data_classification",
            sa.String(length=32),
            nullable=False,
            server_default="PERSONAL_RESTRICTED",
        ),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column(
            "validation_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_personal_market_data_quality_instrument_id", "personal_market_data_quality", ["instrument_id"])
    op.create_index("ix_personal_market_data_quality_outcome", "personal_market_data_quality", ["outcome"])
    op.create_index(
        "ix_p_quality_provider_time",
        "personal_market_data_quality",
        ["provider_code", "validation_timestamp"],
    )
    op.create_index(
        "ix_p_quality_key_time",
        "personal_market_data_quality",
        ["provider_instrument_key", "validation_timestamp"],
    )

    op.create_table(
        "personal_market_data_rejections",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("observation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("quality_score", sa.Float(), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column(
            "data_classification",
            sa.String(length=32),
            nullable=False,
            server_default="PERSONAL_RESTRICTED",
        ),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column(
            "validation_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_personal_market_data_rejections_instrument_id", "personal_market_data_rejections", ["instrument_id"])
    op.create_index(
        "ix_p_rej_provider_time",
        "personal_market_data_rejections",
        ["provider_code", "validation_timestamp"],
    )
    op.create_index(
        "ix_p_rej_key_outcome",
        "personal_market_data_rejections",
        ["provider_instrument_key", "outcome"],
    )

    op.create_table(
        "personal_market_data_health",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False, server_default="UPSTOX"),
        sa.Column("connection_state", sa.String(length=32), nullable=False),
        sa.Column("overall_quality_score", sa.Float(), nullable=False),
        sa.Column("total_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accepted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stale_instruments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics_snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_p_health_provider_time",
        "personal_market_data_health",
        ["provider_code", "recorded_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_p_health_provider_time", table_name="personal_market_data_health")
    op.drop_table("personal_market_data_health")

    op.drop_index("ix_p_rej_key_outcome", table_name="personal_market_data_rejections")
    op.drop_index("ix_p_rej_provider_time", table_name="personal_market_data_rejections")
    op.drop_index("ix_personal_market_data_rejections_instrument_id", table_name="personal_market_data_rejections")
    op.drop_table("personal_market_data_rejections")

    op.drop_index("ix_p_quality_key_time", table_name="personal_market_data_quality")
    op.drop_index("ix_p_quality_provider_time", table_name="personal_market_data_quality")
    op.drop_index("ix_personal_market_data_quality_outcome", table_name="personal_market_data_quality")
    op.drop_index("ix_personal_market_data_quality_instrument_id", table_name="personal_market_data_quality")
    op.drop_table("personal_market_data_quality")
