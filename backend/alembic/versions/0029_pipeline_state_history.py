"""Earlier pipeline results, so history views survive a restart.

Revision ID: 0029_pipeline_state_history
Revises: 0028_pipeline_state_snapshots
Create Date: 2026-12-24 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029_pipeline_state_history"
down_revision: str | None = "0028_pipeline_state_snapshots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pipeline_state_history",
        sa.Column("kind", sa.String(length=32), primary_key=True, nullable=False),
        sa.Column("state_key", sa.String(length=255), primary_key=True, nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), primary_key=True, nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("pipeline_state_history")
