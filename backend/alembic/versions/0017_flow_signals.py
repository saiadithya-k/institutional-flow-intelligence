"""Create signal, rule, history, delivery log, and personal isolation tables.

Revision ID: 0017_flow_signals
Revises: 0016_flow_leaderboards
Create Date: 2026-12-13 04:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_flow_signals"
down_revision: str | None = "0016_flow_leaderboards"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_signal_table(table_name: str, fp_idx: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("lifecycle_status", sa.String(length=24), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("triggering_metrics", sa.JSON(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("data_coverage", sa.Float(), nullable=False),
        sa.Column("trigger_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("evaluation_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_by", sa.String(length=64), nullable=True),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("notification_status", sa.String(length=32), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("calculation_version", sa.String(length=16), nullable=False, server_default="2.3.8"),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("entitlement_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(fp_idx, table_name, ["fingerprint", "lifecycle_status"])


def _create_hist_table(table_name: str, idx_name: str) -> None:
    op.create_table(
        table_name,
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("signal_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(idx_name, table_name, ["signal_id", "recorded_at"])


def upgrade() -> None:
    op.create_table(
        "market_flow_signal_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("rule_id", sa.String(length=64), unique=True, nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("threshold_config", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    _create_signal_table("market_flow_signals", "ix_flow_sig_fp_status")
    op.create_index("ix_flow_sig_mkt_cat", "market_flow_signals", ["market", "category", "evaluation_timestamp"])
    _create_signal_table("personal_flow_signals", "ix_p_flow_sig_fp_status")

    _create_hist_table("market_flow_signal_history", "ix_flow_sig_hist_sid")
    _create_hist_table("personal_flow_signal_history", "ix_p_flow_sig_hist_sid")

    op.create_table(
        "market_flow_alert_delivery_log",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("signal_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False, server_default="internal_stream"),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_alert_deliv_sid", "market_flow_alert_delivery_log", ["signal_id", "recorded_at"])


def downgrade() -> None:
    op.drop_table("market_flow_alert_delivery_log")
    op.drop_table("personal_flow_signal_history")
    op.drop_table("market_flow_signal_history")
    op.drop_table("personal_flow_signals")
    op.drop_table("market_flow_signals")
    op.drop_table("market_flow_signal_rules")
