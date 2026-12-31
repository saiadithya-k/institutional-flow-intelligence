"""Keep the explanation (patterns, freshness, gaps) with each surveillance state and alert.

Revision ID: 0030_surveillance_evidence
Revises: 0029_pipeline_state_history
Create Date: 2027-01-01 05:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_surveillance_evidence"
down_revision: str | None = "0029_pipeline_state_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("surveillance_stock_states", "surveillance_alerts")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("evidence_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "evidence_detail")
