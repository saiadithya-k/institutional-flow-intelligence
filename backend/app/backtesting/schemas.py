"""Pydantic v2 schemas for M3.7 Backtesting & Market Regime Context."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.backtesting.enums import (
    BacktestRunStatus,
    MarketRegimeLabel,
    PositionSizingMethod,
    SignalDirection,
)
from app.entitlements.enums import DataAccessScope
from app.paper_trading.enums import PaperOrderType
from app.paper_trading.schemas import TransactionCostConfig
from app.risk.enums import OrderSide


class HistoricalCandleInput(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    open_time: datetime
    close_time: datetime
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    provider_code: str = "NSE_BSE_PUBLIC"
    ingestion_timestamp: datetime | None = None
    is_synthetic: bool = False


class HistoricalSignalInput(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    signal_timestamp: datetime
    direction: SignalDirection
    strength_score: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=0.0, le=100.0, default=75.0)
    category: str = "INSTITUTIONAL_FLOW"
    order_type: PaperOrderType = PaperOrderType.MARKET
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    available_fill_quantity: Decimal | None = Field(default=None, gt=0)
    is_synthetic: bool = False


class RegimeConfig(BaseModel):
    config_version: str = "3.7.0"
    short_ma_window: int = Field(default=5, ge=2, le=50)
    long_ma_window: int = Field(default=15, ge=3, le=200)
    volatility_window: int = Field(default=10, ge=2, le=100)
    strong_trend_pct: float = Field(default=0.03, gt=0.0)
    weak_trend_pct: float = Field(default=0.005, gt=0.0)
    high_volatility_threshold: float = Field(default=0.035, gt=0.0)


class BacktestConfigRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    market: str = Field(default="NSE", min_length=1, max_length=32)
    symbols: list[str] = Field(min_length=1)
    timeframe: str = Field(default="1d", min_length=1, max_length=16)
    start_time: datetime
    end_time: datetime
    initial_capital: Decimal = Field(default=Decimal("1000000"), gt=0)
    position_sizing_method: PositionSizingMethod = PositionSizingMethod.PCT_OF_EQUITY
    fixed_quantity: Decimal = Field(default=Decimal("10"), gt=0)
    position_size_pct: Decimal = Field(default=Decimal("0.10"), gt=0, le=1)
    entry_strength_threshold: float = Field(default=60.0, ge=0.0, le=100.0)
    exit_after_bars: int = Field(default=3, ge=1, le=100_000)
    cost_config: TransactionCostConfig = Field(default_factory=TransactionCostConfig)
    regime_config: RegimeConfig = Field(default_factory=RegimeConfig)
    annualization_periods: int = Field(default=252, ge=1, le=525_600)
    risk_free_rate: float = Field(default=0.0, ge=0.0, le=0.2)
    forward_horizons: list[int] = Field(default_factory=lambda: [1, 3, 5])


class BacktestRunRequest(BaseModel):
    config_id: UUID | None = None
    config: BacktestConfigRequest | None = None
    idempotency_key: str = Field(min_length=4, max_length=160)
    provider_code: str = Field(default="NSE_BSE_PUBLIC", min_length=1, max_length=64)
    access_scope: DataAccessScope = DataAccessScope.TEAM
    is_synthetic: bool = False
    allow_qualified_run: bool = True
    max_staleness_seconds: float | None = Field(default=None, gt=0.0)
    reference_now: datetime | None = None
    candles: list[HistoricalCandleInput] = Field(default_factory=list)
    signals: list[HistoricalSignalInput] = Field(default_factory=list)


class BacktestPerformanceMetrics(BaseModel):
    total_return_pct: float | None = None
    absolute_pnl: float = 0.0
    cumulative_return: float | None = None
    annualized_return_pct: float | None = None
    max_drawdown_pct: float = 0.0
    max_drawdown_duration_bars: int = 0
    volatility: float | None = None
    downside_deviation: float | None = None
    historical_var_95: float | None = None
    var_methodology: str = "Historical 5th-percentile bar return (requires >= 20 return observations; else null)"
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    calmar_ratio: float | None = None
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float | None = None
    avg_profit: float | None = None
    avg_loss: float | None = None
    profit_factor: float | None = None
    avg_holding_bars: float | None = None
    avg_transaction_cost: float | None = None
    total_slippage_impact: float = 0.0
    insufficient_observation_notes: list[str] = Field(default_factory=list)


class RegimePerformanceGroup(BaseModel):
    regime: MarketRegimeLabel
    trade_count: int = 0
    observation_count: int = 0
    total_pnl: float = 0.0
    win_rate: float | None = None
    profit_factor: float | None = None
    max_drawdown_pct: float = 0.0
    volatility: float | None = None


class SignalEvaluationSummary(BaseModel):
    total_signals: int = 0
    directional_hits: int = 0
    directional_accuracy: float | None = None
    avg_forward_returns_by_horizon: dict[str, float | None] = Field(default_factory=dict)
    false_positive_rate: float | None = None
    by_strength_bucket: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_regime: dict[str, dict[str, Any]] = Field(default_factory=dict)


class BacktestRunSummary(BaseModel):
    run_id: UUID
    config_id: UUID
    idempotency_key: str
    status: BacktestRunStatus
    market: str
    timeframe: str
    provider_code: str
    is_synthetic: bool
    data_coverage_pct: float
    quality_warnings: list[str] = Field(default_factory=list)
    performance: BacktestPerformanceMetrics
    regime_breakdown: list[RegimePerformanceGroup] = Field(default_factory=list)
    signal_summary: SignalEvaluationSummary
    started_at: datetime
    completed_at: datetime | None = None
