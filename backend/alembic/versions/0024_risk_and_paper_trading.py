"""Create M3.6 risk_limit_configs, risk_evaluation_records, paper_accounts, paper_orders, paper_positions, paper_trades, and paper_ledger_entries tables.

Revision ID: 0024_risk_and_paper_trading
Revises: 0023_pipeline_monitoring
Create Date: 2026-12-13 19:25:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_risk_and_paper_trading"
down_revision: str | None = "0023_pipeline_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "risk_limit_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("max_position_size_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_portfolio_exposure_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_instrument_concentration_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_sector_concentration_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_daily_loss_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_drawdown_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_position_loss_pct", sa.Numeric(precision=10, scale=4), nullable=False),
        sa.Column("max_open_positions", sa.Integer(), nullable=False),
        sa.Column("max_price_staleness_seconds", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("require_market_session", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", name="uq_risk_limit_configs_account_id"),
    )
    op.create_index("ix_risk_limit_configs_account_id", "risk_limit_configs", ["account_id"], unique=True)

    op.create_table(
        "risk_evaluation_records",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("evaluation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("rule_id", sa.String(length=128), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("inputs_evaluated", sa.JSON(), nullable=False),
        sa.Column("triggered_constraints", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("evaluation_id", name="uq_risk_eval_evaluation_id"),
    )
    op.create_index("ix_risk_eval_account_time", "risk_evaluation_records", ["account_id", "evaluated_at"], unique=False)
    op.create_index("ix_risk_evaluation_records_decision", "risk_evaluation_records", ["decision"], unique=False)

    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("base_currency", sa.String(length=8), nullable=False),
        sa.Column("initial_capital", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("cash_balance", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("peak_equity", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", name="uq_paper_accounts_account_id"),
    )
    op.create_index("ix_paper_accounts_owner_id", "paper_accounts", ["owner_id"], unique=False)

    op.create_table(
        "paper_orders",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("sector", sa.String(length=64), nullable=True),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("order_type", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("limit_price", sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column("stop_price", sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column("reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("filled_quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("avg_fill_price", sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("risk_decision", sa.String(length=32), nullable=False),
        sa.Column("risk_evaluation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("execution_model_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.account_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("order_id", name="uq_paper_orders_order_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_orders_idempotency_key"),
    )
    op.create_index("ix_paper_orders_account_id", "paper_orders", ["account_id"], unique=False)
    op.create_index("ix_paper_orders_symbol", "paper_orders", ["symbol"], unique=False)

    op.create_table(
        "paper_positions",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("sector", sa.String(length=64), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("avg_entry_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("last_reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("unrealized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.account_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("account_id", "symbol", name="uq_paper_position_account_symbol"),
    )
    op.create_index("ix_paper_positions_account_id", "paper_positions", ["account_id"], unique=False)

    op.create_table(
        "paper_trades",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("trade_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fill_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fees", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("slippage", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("execution_model_version", sa.String(length=32), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.account_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("trade_id", name="uq_paper_trades_trade_id"),
    )
    op.create_index("ix_paper_trades_account_id", "paper_trades", ["account_id"], unique=False)

    op.create_table(
        "paper_ledger_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("entry_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("trade_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("entry_type", sa.String(length=32), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=True),
        sa.Column("symbol", sa.String(length=64), nullable=True),
        sa.Column("side", sa.String(length=16), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fill_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fees", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("slippage", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("cash_before", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("cash_after", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("position_before", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("position_after", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("execution_model_version", sa.String(length=32), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["paper_accounts.account_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("entry_id", name="uq_paper_ledger_entries_entry_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_ledger_entries_idempotency_key"),
    )
    op.create_index("ix_paper_ledger_account_time", "paper_ledger_entries", ["account_id", "executed_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_paper_ledger_account_time", table_name="paper_ledger_entries")
    op.drop_table("paper_ledger_entries")
    op.drop_index("ix_paper_trades_account_id", table_name="paper_trades")
    op.drop_table("paper_trades")
    op.drop_index("ix_paper_positions_account_id", table_name="paper_positions")
    op.drop_table("paper_positions")
    op.drop_index("ix_paper_orders_symbol", table_name="paper_orders")
    op.drop_index("ix_paper_orders_account_id", table_name="paper_orders")
    op.drop_table("paper_orders")
    op.drop_index("ix_paper_accounts_owner_id", table_name="paper_accounts")
    op.drop_table("paper_accounts")
    op.drop_index("ix_risk_evaluation_records_decision", table_name="risk_evaluation_records")
    op.drop_index("ix_risk_eval_account_time", table_name="risk_evaluation_records")
    op.drop_table("risk_evaluation_records")
    op.drop_index("ix_risk_limit_configs_account_id", table_name="risk_limit_configs")
    op.drop_table("risk_limit_configs")
