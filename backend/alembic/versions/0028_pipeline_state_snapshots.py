"""Latest pipeline engine state, so results survive a restart.

Revision ID: 0028_pipeline_state_snapshots
Revises: 0027_institutional_surveillance
Create Date: 2026-12-24 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028_pipeline_state_snapshots"
down_revision: str | None = "0027_institutional_surveillance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pipeline_state_snapshots",
        sa.Column("kind", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("state_key", sa.String(length=255), primary_key=True, nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_pipeline_state_kind_time", "pipeline_state_snapshots", ["kind", "updated_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_pipeline_state_kind_time", table_name="pipeline_state_snapshots")
    op.drop_table("pipeline_state_snapshots")
