"""Saved layouts and price alerts of the Global Terminal.

Revision ID: 0033_global_terminal
Revises: 0032_research_runs
Create Date: 2027-01-01 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033_global_terminal"
down_revision: str | None = "0032_research_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "global_terminal_layouts",
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("commands", sa.JSON(), nullable=False),
        sa.Column("watch", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "global_price_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(length=24), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("base", sa.Float(), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fired_price", sa.Float(), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_global_price_alerts_owner_time", "global_price_alerts", ["owner_user_id", "created_at"])
    op.create_index("ix_global_price_alerts_state", "global_price_alerts", ["state"])


def downgrade() -> None:
    op.drop_table("global_price_alerts")
    op.drop_table("global_terminal_layouts")
