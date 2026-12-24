"""Create M2.4.5 pipeline_diagnostic_records and pipeline_diagnostic_alerts tables.

Revision ID: 0023_pipeline_monitoring
Revises: 0022_fundamental_core
Create Date: 2026-12-13 18:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_pipeline_monitoring"
down_revision: str | None = "0022_fundamental_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pipeline_diagnostic_records",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("diagnostic_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("component", sa.String(length=64), nullable=False),
        sa.Column("failure_category", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.Column("related_id", sa.String(length=128), nullable=True),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("error_description", sa.Text(), nullable=False),
        sa.Column("retry_status", sa.String(length=32), nullable=False, server_default="NONE"),
        sa.Column("recovery_status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("diagnostic_id", name="uq_pipeline_diag_rec_id"),
    )
    op.create_index("ix_diag_component_cat_ts", "pipeline_diagnostic_records", ["component", "failure_category", "created_at"])
    op.create_index("ix_diag_correlation_id", "pipeline_diagnostic_records", ["correlation_id"])

    op.create_table(
        "pipeline_diagnostic_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("alert_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dedup_key", sa.String(length=255), nullable=False),
        sa.Column("condition_type", sa.String(length=48), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("component", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("alert_id", name="uq_pipeline_diag_alert_id"),
        sa.UniqueConstraint("dedup_key", name="uq_pipeline_diag_alert_dedup_key"),
    )
    op.create_index("ix_diag_alert_active_sev", "pipeline_diagnostic_alerts", ["is_active", "severity"])


def downgrade() -> None:
    op.drop_index("ix_diag_alert_active_sev", table_name="pipeline_diagnostic_alerts")
    op.drop_table("pipeline_diagnostic_alerts")
    op.drop_index("ix_diag_correlation_id", table_name="pipeline_diagnostic_records")
    op.drop_index("ix_diag_component_cat_ts", table_name="pipeline_diagnostic_records")
    op.drop_table("pipeline_diagnostic_records")
