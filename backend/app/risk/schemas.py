"""Pydantic schemas for M3.6 Deterministic Risk Management Engine."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.entitlements.enums import DataAccessScope
from app.risk.enums import OrderSide, RiskDecisionStatus


class RiskLimitsConfig(BaseModel):
    """Configurable risk thresholds with conservative, documented defaults (not claimed optimal)."""

    config_version: str = "3.6.0"
    max_position_size_pct: Decimal = Field(default=Decimal("0.2000"), gt=0, le=1)
    max_portfolio_exposure_pct: Decimal = Field(default=Decimal("1.0000"), gt=0, le=5)
    max_instrument_concentration_pct: Decimal = Field(default=Decimal("0.2500"), gt=0, le=1)
    max_sector_concentration_pct: Decimal = Field(default=Decimal("0.4000"), gt=0, le=1)
    max_daily_loss_pct: Decimal = Field(default=Decimal("0.0500"), gt=0, le=1)
    max_drawdown_pct: Decimal = Field(default=Decimal("0.1500"), gt=0, le=1)
    max_position_loss_pct: Decimal = Field(default=Decimal("0.1000"), gt=0, le=1)
    max_open_positions: int = Field(default=20, ge=1, le=500)
    max_price_staleness_seconds: Decimal = Field(default=Decimal("300.00"), gt=0)
    require_market_session: bool = True


class PositionRiskMetrics(BaseModel):
    symbol: str
    instrument_id: int | None = None
    exchange: str
    sector: str | None = None
    quantity: Decimal
    entry_price: Decimal
    current_reference_price: Decimal
    market_value: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    position_concentration_pct: Decimal
    instrument_exposure_pct: Decimal
    position_loss_pct: Decimal


class PortfolioRiskMetrics(BaseModel):
    account_id: UUID
    total_portfolio_value: Decimal
    cash_balance: Decimal
    available_paper_capital: Decimal
    invested_capital: Decimal
    gross_exposure: Decimal
    net_exposure: Decimal
    gross_exposure_pct: Decimal
    drawdown_pct: Decimal
    daily_loss_pct: Decimal
    open_positions_count: int
    diversification_hhi: Decimal
    sector_concentrations: dict[str, Decimal] = Field(default_factory=dict)
    instrument_concentrations: dict[str, Decimal] = Field(default_factory=dict)
    positions: list[PositionRiskMetrics] = Field(default_factory=list)


class RiskPositionSnapshot(BaseModel):
    symbol: str
    instrument_id: int | None = None
    exchange: str = "NSE"
    sector: str | None = None
    quantity: Decimal
    avg_entry_price: Decimal
    current_reference_price: Decimal
    realized_pnl: Decimal = Decimal("0")


class RiskOrderInput(BaseModel):
    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    instrument_id: int | None = None
    exchange: str = Field(default="NSE", min_length=1, max_length=32)
    sector: str | None = None
    provider_code: str = Field(default="UPSTOX", min_length=1, max_length=64)
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    side: OrderSide
    quantity: Decimal
    reference_price: Decimal
    price_timestamp: datetime
    is_trading_session_open: bool = True
    is_instrument_eligible: bool = True
    is_stop_loss_exit: bool = False
    estimated_fees: Decimal = Field(default=Decimal("0"), ge=0)


class RiskPortfolioContext(BaseModel):
    account_id: UUID
    initial_capital: Decimal
    cash_balance: Decimal
    peak_equity: Decimal
    daily_realized_pnl: Decimal = Decimal("0")
    positions: list[RiskPositionSnapshot] = Field(default_factory=list)


class RiskCheckRequest(BaseModel):
    """A user's "what if" order. The server supplies the price, portfolio and limits."""

    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    symbol: str = Field(min_length=1, max_length=64)
    exchange: str = Field(default="NSE", min_length=1, max_length=32)
    side: OrderSide
    quantity: Decimal


class RiskEvaluationRequest(BaseModel):
    order: RiskOrderInput
    portfolio: RiskPortfolioContext | None = None
    limits: RiskLimitsConfig | None = None
    evaluation_time: datetime | None = None
    require_manual_review_above_pct: Decimal | None = Field(default=None, gt=0, le=1)


class RiskDecision(BaseModel):
    evaluation_id: UUID = Field(default_factory=uuid4)
    account_id: UUID
    symbol: str
    decision: RiskDecisionStatus
    rule_id: str
    inputs_evaluated: dict[str, Any] = Field(default_factory=dict)
    triggered_constraints: list[str] = Field(default_factory=list)
    explanation: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    config_version: str = "3.6.0"
    portfolio_metrics: PortfolioRiskMetrics | None = None
