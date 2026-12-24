"""Additive tables for Institutional Activity Surveillance & In-App Alerts.

Revision ID: 0027_institutional_surveillance
Revises: 0026_auth_rbac_audit
Create Date: 2026-12-15 20:45:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_institutional_surveillance"
down_revision: str | None = "0026_auth_rbac_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "surveillance_watchlists",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_user_id", "name", name="uq_surv_wl_owner_name"),
    )
    op.create_index("ix_surv_wl_scope", "surveillance_watchlists", ["access_scope", "owner_user_id"], unique=False)
    op.create_index("ix_surveillance_watchlists_owner_user_id", "surveillance_watchlists", ["owner_user_id"], unique=False)

    op.create_table(
        "surveillance_watchlist_items",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("watchlist_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("priority_level", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["watchlist_id"], ["surveillance_watchlists.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("watchlist_id", "instrument_key", name="uq_surv_wl_item_inst"),
    )
    op.create_index("ix_surv_wl_item_owner_inst", "surveillance_watchlist_items", ["owner_user_id", "instrument_key"], unique=False)
    op.create_index("ix_surveillance_watchlist_items_watchlist_id", "surveillance_watchlist_items", ["watchlist_id"], unique=False)
    op.create_index("ix_surveillance_watchlist_items_owner_user_id", "surveillance_watchlist_items", ["owner_user_id"], unique=False)

    op.create_table(
        "surveillance_stock_states",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_scope_key", sa.String(length=64), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("buying_score", sa.Float(), nullable=False),
        sa.Column("selling_score", sa.Float(), nullable=False),
        sa.Column("activity_intensity", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("persistence_windows", sa.Integer(), nullable=False),
        sa.Column("watchlist_priority", sa.Boolean(), nullable=False),
        sa.Column("coverage_status", sa.String(length=32), nullable=False),
        sa.Column("provenance_kind", sa.String(length=32), nullable=False),
        sa.Column("detector_contributions", sa.JSON(), nullable=False),
        sa.Column("timeframe_confirmations", sa.JSON(), nullable=False),
        sa.Column("data_provenance", sa.JSON(), nullable=False),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_scope_key", "instrument_key", name="uq_surv_stock_scope_inst"),
    )
    op.create_index("ix_surv_stock_market_dir", "surveillance_stock_states", ["market", "direction"], unique=False)
    op.create_index("ix_surveillance_stock_states_owner_scope_key", "surveillance_stock_states", ["owner_scope_key"], unique=False)
    op.create_index("ix_surveillance_stock_states_owner_user_id", "surveillance_stock_states", ["owner_user_id"], unique=False)
    op.create_index("ix_surveillance_stock_states_instrument_key", "surveillance_stock_states", ["instrument_key"], unique=False)

    op.create_table(
        "surveillance_alert_policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_scope_key", sa.String(length=64), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("min_activity_score", sa.Float(), nullable=False),
        sa.Column("min_evidence_confidence", sa.Float(), nullable=False),
        sa.Column("min_detectors", sa.Integer(), nullable=False),
        sa.Column("min_timeframes", sa.Integer(), nullable=False),
        sa.Column("persistence_windows", sa.Integer(), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("watchlist_only", sa.Boolean(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_scope_key", "category", name="uq_surv_policy_scope_cat"),
    )
    op.create_index("ix_surveillance_alert_policies_owner_scope_key", "surveillance_alert_policies", ["owner_scope_key"], unique=False)
    op.create_index("ix_surveillance_alert_policies_owner_user_id", "surveillance_alert_policies", ["owner_user_id"], unique=False)

    op.create_table(
        "surveillance_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("access_scope", sa.String(length=24), nullable=False),
        sa.Column("data_classification", sa.String(length=32), nullable=False),
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("instrument_key", sa.String(length=128), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=24), nullable=False),
        sa.Column("activity_score", sa.Float(), nullable=False),
        sa.Column("buying_score", sa.Float(), nullable=False),
        sa.Column("selling_score", sa.Float(), nullable=False),
        sa.Column("evidence_confidence", sa.Float(), nullable=False),
        sa.Column("activity_intensity", sa.Float(), nullable=False),
        sa.Column("watchlist_priority", sa.Boolean(), nullable=False),
        sa.Column("triggering_detector", sa.String(length=64), nullable=False),
        sa.Column("policy_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("activation_reason", sa.Text(), nullable=False),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("detector_contributions", sa.JSON(), nullable=False),
        sa.Column("timeframe_confirmations", sa.JSON(), nullable=False),
        sa.Column("data_provenance", sa.JSON(), nullable=False),
        sa.Column("provenance_kind", sa.String(length=32), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.String(length=128), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_surv_alert_owner_state", "surveillance_alerts", ["owner_user_id", "lifecycle_state"], unique=False)
    op.create_index("ix_surv_alert_inst_fp", "surveillance_alerts", ["owner_user_id", "fingerprint"], unique=False)
    op.create_index("ix_surveillance_alerts_owner_user_id", "surveillance_alerts", ["owner_user_id"], unique=False)
    op.create_index("ix_surveillance_alerts_instrument_key", "surveillance_alerts", ["instrument_key"], unique=False)

    op.create_table(
        "surveillance_alert_history",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("alert_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("previous_state", sa.String(length=24), nullable=True),
        sa.Column("new_state", sa.String(length=24), nullable=False),
        sa.Column("triggering_detector", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("evidence_snapshot", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alert_id"], ["surveillance_alerts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_surv_hist_alert_time", "surveillance_alert_history", ["alert_id", "recorded_at"], unique=False)
    op.create_index("ix_surveillance_alert_history_alert_id", "surveillance_alert_history", ["alert_id"], unique=False)
    op.create_index("ix_surveillance_alert_history_owner_user_id", "surveillance_alert_history", ["owner_user_id"], unique=False)

    op.create_table(
        "surveillance_preferences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("alerts_enabled", sa.Boolean(), nullable=False),
        sa.Column("buy_alerts_enabled", sa.Boolean(), nullable=False),
        sa.Column("sell_alerts_enabled", sa.Boolean(), nullable=False),
        sa.Column("min_activity_score", sa.Float(), nullable=False),
        sa.Column("min_evidence_confidence", sa.Float(), nullable=False),
        sa.Column("min_persistence_windows", sa.Integer(), nullable=False),
        sa.Column("min_timeframes", sa.Integer(), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False),
        sa.Column("watchlist_priority_boost", sa.Boolean(), nullable=False),
        sa.Column("watchlist_only_alerts", sa.Boolean(), nullable=False),
        sa.Column("muted_symbols", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_user_id", name="uq_surveillance_preferences_owner_user_id"),
    )
    op.create_index("ix_surveillance_preferences_owner_user_id", "surveillance_preferences", ["owner_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_surveillance_preferences_owner_user_id", table_name="surveillance_preferences")
    op.drop_table("surveillance_preferences")

    op.drop_index("ix_surveillance_alert_history_owner_user_id", table_name="surveillance_alert_history")
    op.drop_index("ix_surveillance_alert_history_alert_id", table_name="surveillance_alert_history")
    op.drop_index("ix_surv_hist_alert_time", table_name="surveillance_alert_history")
    op.drop_table("surveillance_alert_history")

    op.drop_index("ix_surveillance_alerts_instrument_key", table_name="surveillance_alerts")
    op.drop_index("ix_surveillance_alerts_owner_user_id", table_name="surveillance_alerts")
    op.drop_index("ix_surv_alert_inst_fp", table_name="surveillance_alerts")
    op.drop_index("ix_surv_alert_owner_state", table_name="surveillance_alerts")
    op.drop_table("surveillance_alerts")

    op.drop_index("ix_surveillance_alert_policies_owner_user_id", table_name="surveillance_alert_policies")
    op.drop_index("ix_surveillance_alert_policies_owner_scope_key", table_name="surveillance_alert_policies")
    op.drop_table("surveillance_alert_policies")

    op.drop_index("ix_surveillance_stock_states_instrument_key", table_name="surveillance_stock_states")
    op.drop_index("ix_surveillance_stock_states_owner_user_id", table_name="surveillance_stock_states")
    op.drop_index("ix_surveillance_stock_states_owner_scope_key", table_name="surveillance_stock_states")
    op.drop_index("ix_surv_stock_market_dir", table_name="surveillance_stock_states")
    op.drop_table("surveillance_stock_states")

    op.drop_index("ix_surveillance_watchlist_items_owner_user_id", table_name="surveillance_watchlist_items")
    op.drop_index("ix_surveillance_watchlist_items_watchlist_id", table_name="surveillance_watchlist_items")
    op.drop_index("ix_surv_wl_item_owner_inst", table_name="surveillance_watchlist_items")
    op.drop_table("surveillance_watchlist_items")

    op.drop_index("ix_surveillance_watchlists_owner_user_id", table_name="surveillance_watchlists")
    op.drop_index("ix_surv_wl_scope", table_name="surveillance_watchlists")
    op.drop_table("surveillance_watchlists")
