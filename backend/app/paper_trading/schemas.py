"""Pydantic schemas for M3.6 Paper Execution & Portfolio Accounting Engine."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope
from app.paper_trading.enums import LedgerEntryType, PaperOrderStatus, PaperOrderType
from app.risk.enums import OrderSide


class TransactionCostConfig(BaseModel):
    """Configurable simulated slippage and transaction-cost assumptions (labelled estimates)."""

    model_version: str = "3.6.0-sim"
    slippage_bps: Decimal = Field(default=Decimal("5.0"), ge=0, le=500)
    fee_bps: Decimal = Field(default=Decimal("3.0"), ge=0, le=500)
    min_fee: Decimal = Field(default=Decimal("0.00"), ge=0)
    note: str = "Simulated cost estimate; not exchange-grade execution fidelity."


class CreatePaperAccountRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    base_currency: str = Field(default="INR", min_length=3, max_length=8)
    initial_capital: Decimal = Field(gt=0)


class PaperAccountResponse(BaseModel):
    account_id: UUID
    owner_id: str
    name: str
    base_currency: str
    initial_capital: Decimal
    cash_balance: Decimal
    peak_equity: Decimal
    realized_pnl: Decimal
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PlacePaperOrderRequest(BaseModel):
    account_id: UUID
    idempotency_key: str = Field(min_length=4, max_length=160)
    symbol: str = Field(min_length=1, max_length=64)
    instrument_id: int | None = None
    exchange: str = Field(default="NSE", min_length=1, max_length=32)
    sector: str | None = None
    provider_code: str = Field(default="UPSTOX", min_length=1, max_length=64)
    access_scope: DataAccessScope = DataAccessScope.PERSONAL
    side: OrderSide
    order_type: PaperOrderType = PaperOrderType.MARKET
    quantity: Decimal
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    reference_price: Decimal
    price_timestamp: datetime
    is_trading_session_open: bool = True
    is_instrument_eligible: bool = True
    available_fill_quantity: Decimal | None = Field(default=None, gt=0)
    cost_config: TransactionCostConfig | None = None


class PaperOrderResponse(BaseModel):
    order_id: UUID
    account_id: UUID
    idempotency_key: str
    symbol: str
    instrument_id: int | None = None
    exchange: str
    side: OrderSide
    order_type: PaperOrderType
    quantity: Decimal
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    reference_price: Decimal
    filled_quantity: Decimal
    avg_fill_price: Decimal | None = None
    status: PaperOrderStatus
    risk_decision: str
    risk_evaluation_id: UUID | None = None
    rejection_reason: str | None = None
    execution_model_version: str
    created_at: datetime
    updated_at: datetime


class PaperPositionResponse(BaseModel):
    symbol: str
    instrument_id: int | None = None
    exchange: str
    sector: str | None = None
    quantity: Decimal
    avg_entry_price: Decimal
    last_reference_price: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    updated_at: datetime


class PaperTradeResponse(BaseModel):
    trade_id: UUID
    account_id: UUID
    order_id: UUID
    symbol: str
    exchange: str
    side: OrderSide
    quantity: Decimal
    reference_price: Decimal
    fill_price: Decimal
    fees: Decimal
    slippage: Decimal
    realized_pnl: Decimal
    execution_model_version: str
    executed_at: datetime


class PaperLedgerEntryResponse(BaseModel):
    entry_id: UUID
    account_id: UUID
    order_id: UUID | None = None
    trade_id: UUID | None = None
    idempotency_key: str
    entry_type: LedgerEntryType
    symbol: str | None = None
    side: str | None = None
    quantity: Decimal
    reference_price: Decimal
    fill_price: Decimal
    fees: Decimal
    slippage: Decimal
    cash_before: Decimal
    cash_after: Decimal
    position_before: Decimal
    position_after: Decimal
    realized_pnl: Decimal
    execution_model_version: str
    executed_at: datetime


class PaperPerformanceResponse(BaseModel):
    account_id: UUID
    initial_capital: Decimal
    cash_balance: Decimal
    market_value: Decimal
    total_equity: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    total_return_pct: Decimal
    peak_equity: Decimal
    drawdown_pct: Decimal
    trades_count: int
    open_positions_count: int
    ledger_integrity_ok: bool


class ReconstructedPortfolioResponse(BaseModel):
    account_id: UUID
    reconstructed_cash: Decimal
    stored_cash: Decimal
    reconstructed_positions: dict[str, Decimal]
    stored_positions: dict[str, Decimal]
    ledger_entries_count: int
    integrity_ok: bool
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
