"""Create M3.7 backtest_configurations, backtest_runs, backtest_trades, backtest_equity_points, backtest_regime_observations, and backtest_signal_evaluations tables.

Revision ID: 0025_backtesting_and_regimes
Revises: 0024_risk_and_paper_trading
Create Date: 2026-12-13 21:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_backtesting_and_regimes"
down_revision: str | None = "0024_risk_and_paper_trading"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "backtest_configurations",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("config_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("initial_capital", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("position_sizing_method", sa.String(length=32), nullable=False),
        sa.Column("config_payload", sa.JSON(), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("config_id", name="uq_backtest_configs_config_id"),
    )

    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("config_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=16), nullable=False),
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("data_coverage_pct", sa.Float(), nullable=False),
        sa.Column("quality_warnings", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("performance_summary", sa.JSON(), nullable=False),
        sa.Column("regime_summary", sa.JSON(), nullable=False),
        sa.Column("signal_summary", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["config_id"], ["backtest_configurations.config_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("run_id", name="uq_backtest_runs_run_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_backtest_runs_idempotency_key"),
    )
    op.create_index("ix_backtest_runs_config_id", "backtest_runs", ["config_id"], unique=False)
    op.create_index("ix_backtest_runs_status", "backtest_runs", ["status"], unique=False)

    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("trade_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("order_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("signal_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("execution_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reference_price", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("fill_price", sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column("fees", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("slippage", sa.Numeric(precision=20, scale=6), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("holding_bars", sa.Integer(), nullable=False),
        sa.Column("regime_at_entry", sa.String(length=32), nullable=False),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.run_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("trade_id", name="uq_backtest_trades_trade_id"),
    )
    op.create_index("ix_backtest_trades_run_id", "backtest_trades", ["run_id"], unique=False)

    op.create_table(
        "backtest_equity_points",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cash", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("market_value", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("equity", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("drawdown_pct", sa.Float(), nullable=False),
        sa.Column("regime", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.run_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_bt_equity_run_time", "backtest_equity_points", ["run_id", "timestamp"], unique=False)

    op.create_table(
        "backtest_regime_observations",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("regime", sa.String(length=32), nullable=False),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.run_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_backtest_regime_observations_run_id", "backtest_regime_observations", ["run_id"], unique=False)

    op.create_table(
        "backtest_signal_evaluations",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True, nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("signal_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("strength_score", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("regime", sa.String(length=32), nullable=False),
        sa.Column("forward_returns", sa.JSON(), nullable=False),
        sa.Column("directional_hit", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.run_id"], ondelete="CASCADE"),
    )
    op.create_index("ix_backtest_signal_evaluations_run_id", "backtest_signal_evaluations", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_backtest_signal_evaluations_run_id", table_name="backtest_signal_evaluations")
    op.drop_table("backtest_signal_evaluations")
    op.drop_index("ix_backtest_regime_observations_run_id", table_name="backtest_regime_observations")
    op.drop_table("backtest_regime_observations")
    op.drop_index("ix_bt_equity_run_time", table_name="backtest_equity_points")
    op.drop_table("backtest_equity_points")
    op.drop_index("ix_backtest_trades_run_id", table_name="backtest_trades")
    op.drop_table("backtest_trades")
    op.drop_index("ix_backtest_runs_status", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_config_id", table_name="backtest_runs")
    op.drop_table("backtest_runs")
    op.drop_table("backtest_configurations")
