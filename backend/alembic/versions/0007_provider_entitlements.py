"""Create provider_entitlements and entitlement_audit_log tables.

Revision ID: 0007_provider_entitlements
Revises: 0006_multi_provider_quotes
Create Date: 2026-12-12 03:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_provider_entitlements"
down_revision: str | None = "0006_multi_provider_quotes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_entitlements",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("entitlement_name", sa.String(length=255), nullable=False),
        sa.Column("access_scope", sa.String(length=32), nullable=False),
        sa.Column("authorization_status", sa.String(length=32), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("allowed_storage", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_retention", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_internal_analytics", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_ml_training", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_backtesting", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_paper_trading", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_team_display", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_redistribution", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_derived_team_display", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_export", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_commercial_use", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("authorization_reference", sa.String(length=255), nullable=True),
        sa.Column("authorization_document_reference", sa.String(length=512), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider_code", name="uq_provider_entitlements_provider_code"),
    )
    op.create_index("ix_provider_entitlements_provider_code", "provider_entitlements", ["provider_code"])
    op.create_index("ix_provider_entitlements_authorization_status", "provider_entitlements", ["authorization_status"])
    op.create_index(
        "ix_provider_entitlements_status_scope",
        "provider_entitlements",
        ["authorization_status", "access_scope"],
    )

    op.create_table(
        "entitlement_audit_log",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "entitlement_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("provider_entitlements.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=True),
        sa.Column("actor", sa.String(length=128), nullable=False, server_default="system"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_entitlement_audit_log_entitlement_id", "entitlement_audit_log", ["entitlement_id"])
    op.create_index("ix_entitlement_audit_log_provider_code", "entitlement_audit_log", ["provider_code"])
    op.create_index(
        "ix_entitlement_audit_provider_created",
        "entitlement_audit_log",
        ["provider_code", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_entitlement_audit_provider_created", table_name="entitlement_audit_log")
    op.drop_index("ix_entitlement_audit_log_provider_code", table_name="entitlement_audit_log")
    op.drop_index("ix_entitlement_audit_log_entitlement_id", table_name="entitlement_audit_log")
    op.drop_table("entitlement_audit_log")

    op.drop_index("ix_provider_entitlements_status_scope", table_name="provider_entitlements")
    op.drop_index("ix_provider_entitlements_authorization_status", table_name="provider_entitlements")
    op.drop_index("ix_provider_entitlements_provider_code", table_name="provider_entitlements")
    op.drop_table("provider_entitlements")
