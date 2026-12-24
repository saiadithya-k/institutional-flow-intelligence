"""Create institutional_activity_candidates, personal_candidates, evidence, and history tables.

Revision ID: 0012_institutional_activity
Revises: 0011_volume_order_flow_analytics
Create Date: 2026-12-12 21:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_institutional_activity"
down_revision: str | None = "0011_volume_order_flow_analytics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_cand_table(table_name: str, uq_name: str, inst_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("candidate_key", sa.String(length=255), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_instrument_key", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("candidate_type", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("lifecycle_status", sa.String(length=24), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("confidence_category", sa.String(length=16), nullable=False),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.3"),
        sa.Column("evidence_categories", sa.JSON(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("candidate_key", name=uq_name),
    )
    op.create_index(f"ix_{table_name}_instrument_id", table_name, ["instrument_id"])
    op.create_index(inst_idx, table_name, ["provider_instrument_key", "last_updated_at"])


def upgrade() -> None:
    _create_cand_table(
        "institutional_activity_candidates",
        "uq_inst_cand_key",
        "ix_inst_cand_inst_time",
    )
    op.create_index(
        "ix_inst_cand_market_status",
        "institutional_activity_candidates",
        ["market", "lifecycle_status"],
    )
    _create_cand_table(
        "personal_institutional_activity_candidates",
        "uq_p_inst_cand_key",
        "ix_p_inst_cand_inst_time",
    )

    op.create_table(
        "institutional_activity_evidence",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("candidate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("detector_name", sa.String(length=64), nullable=False),
        sa.Column("evidence_category", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("observed_metric", sa.Float(), nullable=True),
        sa.Column("baseline_metric", sa.Float(), nullable=True),
        sa.Column("measured_deviation", sa.Float(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("reason_codes", sa.JSON(), nullable=False),
        sa.Column("extra_metadata", sa.JSON(), nullable=False),
        sa.Column("detection_timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_inst_ev_cand_time", "institutional_activity_evidence", ["candidate_id", "detection_timestamp"])

    op.create_table(
        "institutional_activity_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("candidate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_inst_hist_cand_time", "institutional_activity_history", ["candidate_id", "recorded_at"])


def downgrade() -> None:
    op.drop_index("ix_inst_hist_cand_time", table_name="institutional_activity_history")
    op.drop_table("institutional_activity_history")
    op.drop_index("ix_inst_ev_cand_time", table_name="institutional_activity_evidence")
    op.drop_table("institutional_activity_evidence")
    op.drop_index("ix_p_inst_cand_inst_time", table_name="personal_institutional_activity_candidates")
    op.drop_index("ix_personal_institutional_activity_candidates_instrument_id", table_name="personal_institutional_activity_candidates")
    op.drop_table("personal_institutional_activity_candidates")
    op.drop_index("ix_inst_cand_market_status", table_name="institutional_activity_candidates")
    op.drop_index("ix_inst_cand_inst_time", table_name="institutional_activity_candidates")
    op.drop_index("ix_institutional_activity_candidates_instrument_id", table_name="institutional_activity_candidates")
    op.drop_table("institutional_activity_candidates")
