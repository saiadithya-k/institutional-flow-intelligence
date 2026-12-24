"""Pure deterministic risk calculations for M3.6."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.entitlements.enums import DataPurpose
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.risk.enums import OrderSide, RiskDecisionStatus
from app.risk.schemas import (
    PortfolioRiskMetrics,
    PositionRiskMetrics,
    RiskDecision,
    RiskLimitsConfig,
    RiskOrderInput,
    RiskPortfolioContext,
)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def compute_portfolio_risk(
    context: RiskPortfolioContext,
) -> PortfolioRiskMetrics:
    """Compute deterministic position and portfolio risk metrics."""
    invested_capital = Decimal("0")
    gross_exposure = Decimal("0")
    net_exposure = Decimal("0")
    unrealized_total = Decimal("0")

    raw_positions: list[tuple[Any, Decimal, Decimal, Decimal]] = []
    for pos in context.positions:
        if pos.quantity == 0:
            continue
        mv = pos.quantity * pos.current_reference_price
        cost_basis = pos.quantity * pos.avg_entry_price
        upnl = (pos.current_reference_price - pos.avg_entry_price) * pos.quantity
        invested_capital += abs(cost_basis)
        gross_exposure += abs(mv)
        net_exposure += mv
        unrealized_total += upnl
        raw_positions.append((pos, mv, upnl, cost_basis))

    total_equity = context.cash_balance + net_exposure
    denom = total_equity if total_equity > 0 else Decimal("1")

    sector_totals: dict[str, Decimal] = {}
    instrument_totals: dict[str, Decimal] = {}
    pos_metrics: list[PositionRiskMetrics] = []
    hhi = Decimal("0")

    for pos, mv, upnl, cost_basis in raw_positions:
        abs_mv = abs(mv)
        conc = _q4(abs_mv / denom)
        hhi += conc * conc
        pos_loss_pct = (
            _q4(max(Decimal("0"), -upnl) / abs(cost_basis))
            if cost_basis != 0
            else Decimal("0")
        )
        pos_metrics.append(
            PositionRiskMetrics(
                symbol=pos.symbol,
                instrument_id=pos.instrument_id,
                exchange=pos.exchange,
                sector=pos.sector,
                quantity=pos.quantity,
                entry_price=pos.avg_entry_price,
                current_reference_price=pos.current_reference_price,
                market_value=_q4(mv),
                unrealized_pnl=_q4(upnl),
                realized_pnl=_q4(pos.realized_pnl),
                position_concentration_pct=conc,
                instrument_exposure_pct=conc,
                position_loss_pct=pos_loss_pct,
            )
        )
        sec_key = (pos.sector or "UNCLASSIFIED").upper()
        sector_totals[sec_key] = _q4(sector_totals.get(sec_key, Decimal("0")) + conc)
        instrument_totals[pos.symbol] = _q4(instrument_totals.get(pos.symbol, Decimal("0")) + conc)

    peak = max(context.peak_equity, total_equity, Decimal("1"))
    drawdown_pct = _q4(max(Decimal("0"), (peak - total_equity) / peak))
    daily_loss = max(Decimal("0"), -(context.daily_realized_pnl + min(Decimal("0"), unrealized_total)))
    daily_loss_pct = _q4(daily_loss / max(context.initial_capital, Decimal("1")))

    return PortfolioRiskMetrics(
        account_id=context.account_id,
        total_portfolio_value=_q4(total_equity),
        cash_balance=_q4(context.cash_balance),
        available_paper_capital=_q4(max(Decimal("0"), context.cash_balance)),
        invested_capital=_q4(invested_capital),
        gross_exposure=_q4(gross_exposure),
        net_exposure=_q4(net_exposure),
        gross_exposure_pct=_q4(gross_exposure / denom),
        drawdown_pct=drawdown_pct,
        daily_loss_pct=daily_loss_pct,
        open_positions_count=len(pos_metrics),
        diversification_hhi=_q4(hhi),
        sector_concentrations=sector_totals,
        instrument_concentrations=instrument_totals,
        positions=pos_metrics,
    )


def evaluate_order_risk(
    *,
    order: RiskOrderInput,
    portfolio: RiskPortfolioContext,
    limits: RiskLimitsConfig,
    policy_service: DataAccessPolicyService | None = None,
    evaluation_time: datetime | None = None,
    require_manual_review_above_pct: Decimal | None = None,
) -> RiskDecision:
    """Deterministically evaluate order, position, portfolio, and data-quality risk constraints."""
    now = evaluation_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    price_ts = order.price_timestamp
    if price_ts.tzinfo is None:
        price_ts = price_ts.replace(tzinfo=timezone.utc)

    metrics = compute_portfolio_risk(portfolio)
    triggered: list[str] = []
    review_flags: list[str] = []

    # 1. Basic order sanity
    if order.quantity <= 0:
        triggered.append("INVALID_QUANTITY")
    if order.reference_price <= 0:
        triggered.append("INVALID_REFERENCE_PRICE")

    # 2. Instrument & session eligibility
    if not order.is_instrument_eligible:
        triggered.append("INSTRUMENT_INELIGIBLE")
    if limits.require_market_session and not order.is_trading_session_open:
        triggered.append("MARKET_SESSION_CLOSED")

    # 3. Market data freshness
    staleness_seconds = max(0.0, (now - price_ts).total_seconds())
    if Decimal(str(staleness_seconds)) > limits.max_price_staleness_seconds:
        triggered.append("STALE_MARKET_DATA")

    # 4. Provider entitlement check (fail closed when policy service is provided)
    if policy_service is not None:
        try:
            policy_service.require_access(
                provider_code=order.provider_code,
                purpose=DataPurpose.PAPER_TRADING,
                requested_scope=order.access_scope,
            )
        except DataAccessDeniedError as exc:
            triggered.append(f"PROVIDER_ENTITLEMENT_DENIED:{exc.decision.reason_code}")

    # 5. Portfolio loss protection. A stop-loss sale limits the loss, so a loss must not block it.
    loss_limits_apply = not (order.is_stop_loss_exit and order.side == OrderSide.SELL)
    if loss_limits_apply and metrics.daily_loss_pct > limits.max_daily_loss_pct:
        triggered.append("MAX_DAILY_LOSS_EXCEEDED")
    if loss_limits_apply and metrics.drawdown_pct > limits.max_drawdown_pct:
        triggered.append("MAX_PORTFOLIO_DRAWDOWN_EXCEEDED")
    for p in metrics.positions:
        if p.symbol == order.symbol and order.side == OrderSide.BUY and p.position_loss_pct > limits.max_position_loss_pct:
            triggered.append("MAX_POSITION_LOSS_EXCEEDED")

    # 6. Order capital, position size, exposure, and concentration
    notional = order.quantity * order.reference_price if order.quantity > 0 and order.reference_price > 0 else Decimal("0")
    total_equity = max(metrics.total_portfolio_value, Decimal("1"))
    order_pct = _q4(notional / total_equity)

    existing_pos = next((p for p in metrics.positions if p.symbol == order.symbol), None)
    existing_qty = existing_pos.quantity if existing_pos else Decimal("0")
    existing_mv = existing_pos.market_value if existing_pos else Decimal("0")

    if order.side == OrderSide.BUY:
        required_cash = notional + order.estimated_fees
        if required_cash > portfolio.cash_balance:
            triggered.append("INSUFFICIENT_PAPER_CAPITAL")
        if existing_pos is None and metrics.open_positions_count >= limits.max_open_positions:
            triggered.append("MAX_OPEN_POSITIONS_EXCEEDED")

        projected_pos_mv = existing_mv + notional
        projected_pos_pct = _q4(projected_pos_mv / total_equity)
        if projected_pos_pct > limits.max_position_size_pct:
            triggered.append("MAX_POSITION_SIZE_EXCEEDED")
        if projected_pos_pct > limits.max_instrument_concentration_pct:
            triggered.append("MAX_INSTRUMENT_CONCENTRATION_EXCEEDED")

        projected_gross_pct = _q4((metrics.gross_exposure + notional) / total_equity)
        if projected_gross_pct > limits.max_portfolio_exposure_pct:
            triggered.append("MAX_PORTFOLIO_EXPOSURE_EXCEEDED")

        sec_key = (order.sector or "UNCLASSIFIED").upper()
        cur_sec_pct = metrics.sector_concentrations.get(sec_key, Decimal("0"))
        projected_sec_pct = _q4(cur_sec_pct + order_pct)
        if projected_sec_pct > limits.max_sector_concentration_pct:
            triggered.append("MAX_SECTOR_CONCENTRATION_EXCEEDED")

        if require_manual_review_above_pct is not None and order_pct > require_manual_review_above_pct:
            review_flags.append("MANUAL_REVIEW_SIZE_THRESHOLD")
    else:
        if order.quantity > existing_qty:
            triggered.append("INSUFFICIENT_POSITION_FOR_SELL")

    if triggered:
        decision = RiskDecisionStatus.REJECTED
        rule_id = f"RISK_REJECT:{triggered[0]}"
        explanation = f"Order rejected by deterministic risk engine: {', '.join(triggered)}."
    elif review_flags:
        decision = RiskDecisionStatus.REQUIRES_REVIEW
        rule_id = f"RISK_REVIEW:{review_flags[0]}"
        explanation = f"Order requires manual review: {', '.join(review_flags)}."
    else:
        decision = RiskDecisionStatus.APPROVED
        rule_id = "RISK_APPROVED_ALL_GATES"
        explanation = "All position, portfolio, exposure, loss, session, and data-freshness checks passed."

    return RiskDecision(
        account_id=order.account_id,
        symbol=order.symbol,
        decision=decision,
        rule_id=rule_id,
        inputs_evaluated={
            "side": order.side.value,
            "quantity": str(order.quantity),
            "reference_price": str(order.reference_price),
            "notional": str(_q4(notional)),
            "staleness_seconds": round(staleness_seconds, 3),
            "cash_balance": str(_q4(portfolio.cash_balance)),
            "total_portfolio_value": str(metrics.total_portfolio_value),
            "gross_exposure_pct": str(metrics.gross_exposure_pct),
            "drawdown_pct": str(metrics.drawdown_pct),
            "daily_loss_pct": str(metrics.daily_loss_pct),
        },
        triggered_constraints=triggered or review_flags,
        explanation=explanation,
        timestamp=now,
        config_version=limits.config_version,
        portfolio_metrics=metrics,
    )
