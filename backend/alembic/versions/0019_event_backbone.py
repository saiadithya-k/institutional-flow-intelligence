"""Create event processing, delivery attempt, DLQ, replay, consumer registry, and personal isolation tables.

Revision ID: 0019_event_backbone
Revises: 0018_pipeline_orchestration
Create Date: 2026-12-13 04:50:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_event_backbone"
down_revision: str | None = "0018_pipeline_orchestration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_proc_table(table_name: str, uq_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("stream_id", sa.String(length=64), nullable=False),
        sa.Column("stream_name", sa.String(length=128), nullable=False),
        sa.Column("consumer_group", sa.String(length=64), nullable=False),
        sa.Column("consumer_name", sa.String(length=64), nullable=False),
        sa.Column("processing_version", sa.String(length=16), nullable=False, server_default="2.4.2"),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("delivery_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("error_class", sa.String(length=24), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name=uq_name),
    )
    op.create_index(idx_name, table_name, ["event_id", "consumer_group"])


def _create_dlq_table(table_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("stream_id", sa.String(length=64), nullable=False),
        sa.Column("stream_name", sa.String(length=128), nullable=False),
        sa.Column("consumer_group", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("event_version", sa.String(length=16), nullable=False),
        sa.Column("correlation_id", sa.String(length=128), nullable=False),
        sa.Column("failure_category", sa.String(length=24), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=False),
        sa.Column("delivery_attempts", sa.Integer(), nullable=False),
        sa.Column("disposition", sa.String(length=24), nullable=False),
        sa.Column("original_envelope", sa.JSON(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("first_failed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("final_failed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(idx_name, table_name, ["disposition", "stream_name"])


def upgrade() -> None:
    _create_proc_table("event_processing_records", "uq_evt_proc_idem", "ix_evt_proc_eid_grp")
    _create_proc_table("personal_event_processing_records", "uq_p_evt_proc_idem", "ix_p_evt_proc_eid_grp")

    op.create_table(
        "event_delivery_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("consumer_group", sa.String(length=64), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("error_class", sa.String(length=24), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("attempted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_evt_deliv_eid", "event_delivery_attempts", ["event_id", "attempted_at"])

    _create_dlq_table("event_dead_letters", "ix_evt_dlq_disp_stream")
    _create_dlq_table("personal_event_dead_letters", "ix_p_evt_dlq_disp_stream")

    op.create_table(
        "event_replay_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("dlq_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("original_event_id", sa.String(length=128), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("permitted", sa.Boolean(), nullable=False),
        sa.Column("outcome", sa.String(length=48), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("replayed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_evt_replay_dlq", "event_replay_history", ["dlq_id", "replayed_at"])

    op.create_table(
        "consumer_group_registry",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("stream_name", sa.String(length=128), nullable=False),
        sa.Column("group_name", sa.String(length=64), nullable=False),
        sa.Column("consumer_name", sa.String(length=64), nullable=False),
        sa.Column("last_active_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("stream_name", "group_name", "consumer_name", name="uq_cg_reg_key"),
    )


def downgrade() -> None:
    op.drop_table("consumer_group_registry")
    op.drop_table("event_replay_history")
    op.drop_table("personal_event_dead_letters")
    op.drop_table("event_dead_letters")
    op.drop_table("event_delivery_attempts")
    op.drop_table("personal_event_processing_records")
    op.drop_table("event_processing_records")
