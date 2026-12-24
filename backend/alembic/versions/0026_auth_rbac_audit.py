"""Create M3.8 security_users, roles, permissions, tokens, audit logs, and owner_user_id columns.

Revision ID: 0026_auth_rbac_audit
Revises: 0025_backtesting_and_regimes
Create Date: 2026-12-14 01:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_auth_rbac_audit"
down_revision: str | None = "0025_backtesting_and_regimes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "security_users",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("is_super_admin", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_security_users_user_id"),
        sa.UniqueConstraint("email", name="uq_security_users_email"),
        sa.UniqueConstraint("username", name="uq_security_users_username"),
    )
    op.create_index("ix_security_users_status", "security_users", ["status"], unique=False)

    op.create_table(
        "security_roles",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("name", name="uq_security_roles_name"),
    )

    op.create_table(
        "security_permissions",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("code", sa.String(length=96), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.UniqueConstraint("code", name="uq_security_permissions_code"),
    )

    op.create_table(
        "security_user_roles",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("role_name", sa.String(length=64), nullable=False),
        sa.Column("assigned_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["security_users.user_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "role_name", name="uq_security_user_role"),
    )
    op.create_index("ix_security_user_roles_user_id", "security_user_roles", ["user_id"], unique=False)

    op.create_table(
        "security_role_permissions",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("role_name", sa.String(length=64), nullable=False),
        sa.Column("permission_code", sa.String(length=96), nullable=False),
        sa.UniqueConstraint("role_name", "permission_code", name="uq_security_role_perm"),
    )
    op.create_index("ix_security_role_permissions_role_name", "security_role_permissions", ["role_name"], unique=False)

    op.create_table(
        "security_refresh_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("jti", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("family_id", sa.String(length=128), nullable=False),
        sa.Column("is_revoked", sa.Boolean(), nullable=False),
        sa.Column("replaced_by_jti", sa.String(length=128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["security_users.user_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("jti", name="uq_security_refresh_jti"),
        sa.UniqueConstraint("token_hash", name="uq_security_refresh_hash"),
    )
    op.create_index("ix_security_refresh_tokens_user_id", "security_refresh_tokens", ["user_id"], unique=False)
    op.create_index("ix_security_refresh_tokens_family_id", "security_refresh_tokens", ["family_id"], unique=False)

    op.create_table(
        "security_revoked_tokens",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("jti", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("jti", name="uq_security_revoked_jti"),
    )

    op.create_table(
        "security_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("audit_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("target_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("audit_id", name="uq_security_audit_id"),
    )
    op.create_index("ix_security_audit_time", "security_audit_logs", ["created_at"], unique=False)
    op.create_index("ix_security_audit_logs_event_type", "security_audit_logs", ["event_type"], unique=False)

    op.add_column("paper_accounts", sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=True))
    op.create_index("ix_paper_accounts_owner_user_id", "paper_accounts", ["owner_user_id"], unique=False)
    op.add_column("backtest_runs", sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=True))
    op.create_index("ix_backtest_runs_owner_user_id", "backtest_runs", ["owner_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_backtest_runs_owner_user_id", table_name="backtest_runs")
    op.drop_column("backtest_runs", "owner_user_id")
    op.drop_index("ix_paper_accounts_owner_user_id", table_name="paper_accounts")
    op.drop_column("paper_accounts", "owner_user_id")
    op.drop_index("ix_security_audit_logs_event_type", table_name="security_audit_logs")
    op.drop_index("ix_security_audit_time", table_name="security_audit_logs")
    op.drop_table("security_audit_logs")
    op.drop_table("security_revoked_tokens")
    op.drop_index("ix_security_refresh_tokens_family_id", table_name="security_refresh_tokens")
    op.drop_index("ix_security_refresh_tokens_user_id", table_name="security_refresh_tokens")
    op.drop_table("security_refresh_tokens")
    op.drop_index("ix_security_role_permissions_role_name", table_name="security_role_permissions")
    op.drop_table("security_role_permissions")
    op.drop_index("ix_security_user_roles_user_id", table_name="security_user_roles")
    op.drop_table("security_user_roles")
    op.drop_table("security_permissions")
    op.drop_table("security_roles")
    op.drop_index("ix_security_users_status", table_name="security_users")
    op.drop_table("security_users")
