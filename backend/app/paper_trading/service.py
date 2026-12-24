"""Service layer for M3.6 Simulated Paper Execution & Portfolio Accounting."""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
import time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import EventType
from app.core.config import Settings
from app.core.exceptions import IFIException
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.monitoring.service import PipelineMonitoringService
from app.paper_trading.enums import LedgerEntryType, PaperOrderStatus, PaperOrderType
from app.paper_trading.execution import SimulatedFillResult, simulate_order_execution
from app.paper_trading.models import (
    PaperAccountModel,
    PaperLedgerEntryModel,
    PaperOrderModel,
    PaperPositionModel,
    PaperTradeModel,
)
from app.paper_trading.pricing import PaperPriceService, ServerPrice
from app.paper_trading.schemas import (
    CreatePaperAccountRequest,
    PaperAccountResponse,
    PaperLedgerEntryResponse,
    PaperOrderResponse,
    PaperPerformanceResponse,
    PaperPositionResponse,
    PaperTradeResponse,
    PlacePaperOrderRequest,
    ReconstructedPortfolioResponse,
    TransactionCostConfig,
)
from app.risk.enums import OrderSide, RiskDecisionStatus
from app.risk.schemas import (
    RiskCheckRequest,
    RiskDecision,
    RiskEvaluationRequest,
    RiskOrderInput,
    RiskPortfolioContext,
    RiskPositionSnapshot,
)
from app.risk.service import RiskManagementService

logger = logging.getLogger(__name__)

OPEN_STATUSES = (PaperOrderStatus.PENDING_TRIGGER.value, PaperOrderStatus.PARTIALLY_FILLED.value)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


class PaperTradingService:
    """Transactional paper-only execution and ledger-backed portfolio accounting service."""

    def __init__(
        self,
        *,
        settings: Settings,
        risk_service: RiskManagementService,
        event_backbone: EventBackboneService | None = None,
        monitoring_service: PipelineMonitoringService | None = None,
        price_service: PaperPriceService | None = None,
    ) -> None:
        self.settings = settings
        self.risk_service = risk_service
        self.event_backbone = event_backbone
        self.monitoring_service = monitoring_service
        self.price_service = price_service or PaperPriceService(policy_service=risk_service.policy_service)

    def assert_paper_only_boundary(self) -> None:
        if self.settings.ENABLE_LIVE_TRADING or not self.settings.ENABLE_PAPER_TRADING:
            raise IFIException(
                status_code=403,
                error_code="LIVE_TRADING_DISABLED",
                message="Live trading is strictly disabled; only simulated paper execution is permitted.",
            )

    @staticmethod
    def _require_owner(owner_id: str | None) -> str:
        if not owner_id or not owner_id.strip():
            raise IFIException(
                status_code=401,
                error_code="OWNER_AUTH_REQUIRED",
                message="Authorized owner identity (X-IFI-Owner) is required.",
            )
        return owner_id.strip()

    @staticmethod
    def validate_owner_consistency(
        *,
        principal_user_id: UUID,
        principal_username: str,
        x_ifi_owner: str | None,
    ) -> str:
        """
        Derive canonical owner from verified principal; X-IFI-Owner may only act as a consistency check.
        """
        if x_ifi_owner is not None and x_ifi_owner.strip():
            cleaned = x_ifi_owner.strip()
            if cleaned not in {str(principal_user_id), principal_username}:
                raise IFIException(
                    status_code=403,
                    error_code="FORGED_OWNER_HEADER",
                    message="X-IFI-Owner header does not match authenticated user identity.",
                )
        return str(principal_user_id)

    async def _get_owned_account(
        self,
        *,
        account_id: UUID,
        owner_id: str,
        session: AsyncSession,
    ) -> PaperAccountModel:
        clean_owner = self._require_owner(owner_id)
        acct = (
            await session.execute(
                select(PaperAccountModel).where(PaperAccountModel.account_id == account_id)
            )
        ).scalar_one_or_none()
        if acct is None:
            raise IFIException(
                status_code=404,
                error_code="PAPER_ACCOUNT_NOT_FOUND",
                message=f"Paper account {account_id} not found.",
            )
        if acct.owner_user_id is not None:
            if str(acct.owner_user_id) != clean_owner and acct.owner_id != clean_owner:
                raise IFIException(
                    status_code=403,
                    error_code="ACCOUNT_ACCESS_DENIED",
                    message="Caller is not authorized to access this paper account.",
                )
        elif acct.owner_id != clean_owner:
            raise IFIException(
                status_code=403,
                error_code="ACCOUNT_ACCESS_DENIED",
                message="Caller is not authorized to access this paper account.",
            )
        return acct

    @staticmethod
    def _to_account_resp(m: PaperAccountModel) -> PaperAccountResponse:
        return PaperAccountResponse(
            account_id=m.account_id,
            owner_id=m.owner_id,
            name=m.name,
            base_currency=m.base_currency,
            initial_capital=m.initial_capital,
            cash_balance=m.cash_balance,
            peak_equity=m.peak_equity,
            realized_pnl=m.realized_pnl,
            is_active=m.is_active,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    @staticmethod
    def _to_order_resp(m: PaperOrderModel) -> PaperOrderResponse:
        return PaperOrderResponse(
            order_id=m.order_id,
            account_id=m.account_id,
            idempotency_key=m.idempotency_key,
            symbol=m.symbol,
            instrument_id=m.instrument_id,
            exchange=m.exchange,
            side=OrderSide(m.side),
            order_type=PaperOrderType(m.order_type),
            quantity=m.quantity,
            limit_price=m.limit_price,
            stop_price=m.stop_price,
            reference_price=m.reference_price,
            filled_quantity=m.filled_quantity,
            avg_fill_price=m.avg_fill_price,
            status=PaperOrderStatus(m.status),
            risk_decision=m.risk_decision,
            risk_evaluation_id=m.risk_evaluation_id,
            rejection_reason=m.rejection_reason,
            execution_model_version=m.execution_model_version,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def create_account(
        self,
        *,
        owner_id: str,
        req: CreatePaperAccountRequest,
        session: AsyncSession,
    ) -> PaperAccountResponse:
        self.assert_paper_only_boundary()
        clean_owner = self._require_owner(owner_id)
        now = datetime.now(timezone.utc)
        acct_id = uuid4()
        try:
            owner_uuid: UUID | None = UUID(clean_owner)
        except ValueError:
            owner_uuid = None
        acct = PaperAccountModel(
            account_id=acct_id,
            owner_user_id=owner_uuid,
            owner_id=clean_owner,
            name=req.name,
            base_currency=req.base_currency.upper(),
            initial_capital=_q4(req.initial_capital),
            cash_balance=_q4(req.initial_capital),
            peak_equity=_q4(req.initial_capital),
            realized_pnl=Decimal("0.0000"),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        session.add(acct)
        init_ledger = PaperLedgerEntryModel(
            entry_id=uuid4(),
            account_id=acct_id,
            order_id=None,
            trade_id=None,
            idempotency_key=f"acct-init-{acct_id}",
            entry_type=LedgerEntryType.ACCOUNT_INIT.value,
            quantity=Decimal("0"),
            reference_price=Decimal("0"),
            fill_price=Decimal("0"),
            fees=Decimal("0"),
            slippage=Decimal("0"),
            cash_before=Decimal("0.0000"),
            cash_after=_q4(req.initial_capital),
            position_before=Decimal("0"),
            position_after=Decimal("0"),
            realized_pnl=Decimal("0.0000"),
            execution_model_version="3.6.0-sim",
            executed_at=now,
        )
        session.add(init_ledger)
        await session.flush()
        return self._to_account_resp(acct)

    async def list_accounts(self, *, owner_id: str, session: AsyncSession) -> list[PaperAccountResponse]:
        clean_owner = self._require_owner(owner_id)
        rows = (
            await session.execute(
                select(PaperAccountModel)
                .where(PaperAccountModel.owner_id == clean_owner)
                .order_by(PaperAccountModel.created_at.desc())
            )
        ).scalars().all()
        return [self._to_account_resp(r) for r in rows]

    async def get_account(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> PaperAccountResponse:
        acct = await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        return self._to_account_resp(acct)

    async def build_portfolio_context(
        self, *, account: PaperAccountModel, session: AsyncSession
    ) -> RiskPortfolioContext:
        positions = (
            await session.execute(
                select(PaperPositionModel).where(PaperPositionModel.account_id == account.account_id)
            )
        ).scalars().all()
        snaps = [
            RiskPositionSnapshot(
                symbol=p.symbol,
                instrument_id=p.instrument_id,
                exchange=p.exchange,
                sector=p.sector,
                quantity=p.quantity,
                avg_entry_price=p.avg_entry_price,
                current_reference_price=p.last_reference_price,
                realized_pnl=p.realized_pnl,
            )
            for p in positions
            if p.quantity != 0
        ]
        return RiskPortfolioContext(
            account_id=account.account_id,
            initial_capital=account.initial_capital,
            cash_balance=account.cash_balance,
            peak_equity=account.peak_equity,
            daily_realized_pnl=account.realized_pnl,
            positions=snaps,
        )

    async def _price_for(
        self,
        account: PaperAccountModel,
        *,
        symbol: str,
        exchange: str,
        side: OrderSide,
        session: AsyncSession,
    ) -> ServerPrice:
        price = await self.price_service.get_price(symbol=symbol, exchange=exchange, side=side, session=session)
        if price.currency != account.base_currency.upper():
            raise IFIException(
                status_code=422,
                error_code="CURRENCY_MISMATCH",
                message=f"{price.symbol} trades in {price.currency}, but this account holds {account.base_currency}.",
            )
        return price

    async def _evaluate_risk(
        self,
        account: PaperAccountModel,
        *,
        price: ServerPrice,
        side: OrderSide,
        quantity: Decimal,
        cost_cfg: TransactionCostConfig,
        session: AsyncSession,
        order_type: PaperOrderType = PaperOrderType.MARKET,
    ) -> RiskDecision:
        notional = max(Decimal("0"), quantity * price.price)
        return await self.risk_service.evaluate(
            RiskEvaluationRequest(
                order=RiskOrderInput(
                    account_id=account.account_id,
                    symbol=price.symbol,
                    instrument_id=price.instrument_id,
                    exchange=price.exchange,
                    sector=price.sector,
                    provider_code=price.provider_code,
                    access_scope=price.access_scope,
                    side=side,
                    quantity=quantity,
                    reference_price=price.price,
                    price_timestamp=price.timestamp,
                    is_trading_session_open=price.is_session_open,
                    is_instrument_eligible=price.is_eligible,
                    is_stop_loss_exit=order_type == PaperOrderType.STOP_LOSS and side == OrderSide.SELL,
                    estimated_fees=max(cost_cfg.min_fee, _q4(notional * (cost_cfg.fee_bps / Decimal("10000")))),
                ),
                portfolio=await self.build_portfolio_context(account=account, session=session),
            ),
            session=session,
        )

    async def check_risk(
        self, *, owner_id: str, req: RiskCheckRequest, session: AsyncSession
    ) -> RiskDecision:
        """Run the risk check for an order without placing it."""
        acct = await self._get_owned_account(account_id=req.account_id, owner_id=owner_id, session=session)
        price = await self._price_for(acct, symbol=req.symbol, exchange=req.exchange, side=req.side, session=session)
        return await self._evaluate_risk(
            acct, price=price, side=req.side, quantity=req.quantity, cost_cfg=TransactionCostConfig(), session=session
        )

    async def place_order(
        self,
        *,
        owner_id: str,
        req: PlacePaperOrderRequest,
        session: AsyncSession,
        cost_config: TransactionCostConfig | None = None,
        available_fill_quantity: Decimal | None = None,
    ) -> PaperOrderResponse:
        """Simulate an order at the server's own market price.

        `cost_config` and `available_fill_quantity` are for trusted callers. No route passes them on.
        """
        t0 = time.perf_counter()
        self.assert_paper_only_boundary()
        acct = await self._get_owned_account(account_id=req.account_id, owner_id=owner_id, session=session)
        acct = await self._lock_account(acct.account_id, session)

        # Duplicate order / idempotency protection
        existing = (
            await session.execute(
                select(PaperOrderModel).where(PaperOrderModel.idempotency_key == req.idempotency_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.account_id != acct.account_id:
                raise IFIException(
                    status_code=403,
                    error_code="ACCOUNT_ACCESS_DENIED",
                    message="Idempotency key belongs to another account.",
                )
            if self.monitoring_service is not None:
                self.monitoring_service.record_paper_order(duplicate_prevented=True)
            return self._to_order_resp(existing)

        cost_cfg = cost_config or TransactionCostConfig()
        price = await self._price_for(acct, symbol=req.symbol, exchange=req.exchange, side=req.side, session=session)
        risk_decision = await self._evaluate_risk(
            acct,
            price=price,
            side=req.side,
            quantity=req.quantity,
            cost_cfg=cost_cfg,
            session=session,
            order_type=req.order_type,
        )

        now = datetime.now(timezone.utc)
        order = PaperOrderModel(
            order_id=uuid4(),
            account_id=acct.account_id,
            idempotency_key=req.idempotency_key,
            instrument_id=price.instrument_id,
            symbol=price.symbol,
            exchange=price.exchange,
            sector=price.sector,
            provider_code=price.provider_code,
            side=req.side.value,
            order_type=req.order_type.value,
            quantity=req.quantity,
            limit_price=req.limit_price,
            stop_price=req.stop_price,
            reference_price=price.price,
            filled_quantity=Decimal("0"),
            avg_fill_price=None,
            status=PaperOrderStatus.CREATED.value,
            risk_decision=risk_decision.decision.value,
            risk_evaluation_id=risk_decision.evaluation_id,
            rejection_reason=None,
            execution_model_version=cost_cfg.model_version,
            created_at=now,
            updated_at=now,
        )
        session.add(order)
        await session.flush()

        await self._emit_paper_event(
            EventType.PAPER_ORDER_CREATED,
            price.provider_code,
            {"order_id": str(order.order_id), "symbol": order.symbol, "side": order.side},
        )

        if risk_decision.decision != RiskDecisionStatus.APPROVED:
            order.status = PaperOrderStatus.REJECTED.value
            order.rejection_reason = risk_decision.explanation
            order.updated_at = datetime.now(timezone.utc)
            await session.flush()
            stale_rej = "STALE_MARKET_DATA" in risk_decision.triggered_constraints
            if self.monitoring_service is not None:
                self.monitoring_service.record_paper_order(
                    filled=False,
                    failed=True,
                    stale_rejected=stale_rej,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )
            await self._emit_paper_event(
                EventType.PAPER_ORDER_REJECTED,
                price.provider_code,
                {"order_id": str(order.order_id), "reason": order.rejection_reason},
            )
            return self._to_order_resp(order)

        await self._emit_paper_event(
            EventType.PAPER_ORDER_APPROVED,
            price.provider_code,
            {"order_id": str(order.order_id), "symbol": order.symbol},
        )

        sim = simulate_order_execution(
            side=req.side,
            order_type=req.order_type,
            quantity=req.quantity,
            reference_price=price.price,
            limit_price=req.limit_price,
            stop_price=req.stop_price,
            available_fill_quantity=available_fill_quantity,
            cost_config=cost_cfg,
        )

        if sim.status in {PaperOrderStatus.REJECTED, PaperOrderStatus.PENDING_TRIGGER}:
            order.status = sim.status.value
            order.rejection_reason = sim.reason
            order.updated_at = datetime.now(timezone.utc)
            await session.flush()
            if self.monitoring_service is not None:
                self.monitoring_service.record_paper_order(
                    filled=False,
                    failed=(sim.status == PaperOrderStatus.REJECTED),
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                )
            return self._to_order_resp(order)

        await self._fill(order, acct, price=price, sim=sim, cost_cfg=cost_cfg, session=session)
        if self.monitoring_service is not None:
            filled = order.status != PaperOrderStatus.REJECTED.value
            self.monitoring_service.record_paper_order(
                filled=filled, failed=not filled, latency_ms=(time.perf_counter() - t0) * 1000.0
            )
        return self._to_order_resp(order)

    async def _fill(
        self,
        order: PaperOrderModel,
        acct: PaperAccountModel,
        *,
        price: ServerPrice,
        sim: SimulatedFillResult,
        cost_cfg: TransactionCostConfig,
        session: AsyncSession,
    ) -> bool:
        """Book a fill: cash, position, trade and ledger. The caller must hold the account's row lock.

        Returns False, with the reason on the order, if the account cannot cover it.
        """
        side = OrderSide(order.side)
        assert sim.fill_price is not None
        fill_qty = sim.filled_quantity
        fill_price = sim.fill_price
        fees = sim.fees
        slippage = sim.slippage

        pos = (
            await session.execute(
                select(PaperPositionModel).where(
                    PaperPositionModel.account_id == acct.account_id,
                    PaperPositionModel.symbol == price.symbol,
                )
            )
        ).scalar_one_or_none()

        cash_before = acct.cash_balance
        pos_before = pos.quantity if pos is not None else Decimal("0")
        realized_pnl = Decimal("0.0000")

        if side == OrderSide.BUY:
            total_cost = _q4(fill_qty * fill_price + fees)
            if total_cost > cash_before:
                self._refuse(order, "Insufficient paper cash after simulated slippage and fees.")
                await session.flush()
                return False
            cash_after = _q4(cash_before - total_cost)
            if pos is None:
                pos = PaperPositionModel(
                    account_id=acct.account_id,
                    symbol=price.symbol,
                    instrument_id=price.instrument_id,
                    exchange=price.exchange,
                    sector=price.sector,
                    quantity=fill_qty,
                    avg_entry_price=fill_price,
                    last_reference_price=price.price,
                    realized_pnl=Decimal("0.0000"),
                    unrealized_pnl=_q4((price.price - fill_price) * fill_qty),
                )
                session.add(pos)
            else:
                new_qty = pos.quantity + fill_qty
                new_avg = (
                    ((pos.quantity * pos.avg_entry_price) + (fill_qty * fill_price)) / new_qty
                    if new_qty > 0
                    else Decimal("0")
                )
                pos.quantity = new_qty
                pos.avg_entry_price = new_avg
                pos.last_reference_price = price.price
                pos.unrealized_pnl = _q4((price.price - new_avg) * new_qty)
            pos_after = pos.quantity
            entry_type = LedgerEntryType.BUY_FILL
        else:
            if pos is None or pos.quantity < fill_qty:
                self._refuse(order, "The account no longer holds enough to sell.")
                await session.flush()
                return False
            proceeds = _q4(fill_qty * fill_price - fees)
            cash_after = _q4(cash_before + proceeds)
            realized_pnl = _q4((fill_price - pos.avg_entry_price) * fill_qty - fees)
            pos.quantity = pos.quantity - fill_qty
            pos.realized_pnl = _q4(pos.realized_pnl + realized_pnl)
            pos.last_reference_price = price.price
            pos.unrealized_pnl = _q4((price.price - pos.avg_entry_price) * pos.quantity)
            pos_after = pos.quantity
            entry_type = LedgerEntryType.SELL_FILL

        acct.cash_balance = cash_after
        acct.realized_pnl = _q4(acct.realized_pnl + realized_pnl)
        acct.updated_at = datetime.now(timezone.utc)

        # Update peak equity
        all_pos = (
            await session.execute(
                select(PaperPositionModel).where(PaperPositionModel.account_id == acct.account_id)
            )
        ).scalars().all()
        total_mv = sum((p.quantity * p.last_reference_price for p in all_pos), Decimal("0"))
        total_equity = _q4(acct.cash_balance + total_mv)
        if total_equity > acct.peak_equity:
            acct.peak_equity = total_equity

        filled_before = order.filled_quantity
        total_filled = filled_before + fill_qty
        order.avg_fill_price = (
            filled_before * (order.avg_fill_price or Decimal("0")) + fill_qty * fill_price
        ) / total_filled
        order.status = sim.status.value
        order.filled_quantity = total_filled
        order.rejection_reason = None
        order.updated_at = datetime.now(timezone.utc)

        exec_ts = datetime.now(timezone.utc)
        trade = PaperTradeModel(
            trade_id=uuid4(),
            account_id=acct.account_id,
            order_id=order.order_id,
            instrument_id=price.instrument_id,
            symbol=price.symbol,
            exchange=price.exchange,
            side=order.side,
            quantity=fill_qty,
            reference_price=price.price,
            fill_price=fill_price,
            fees=fees,
            slippage=slippage,
            realized_pnl=realized_pnl,
            execution_model_version=cost_cfg.model_version,
            executed_at=exec_ts,
        )
        session.add(trade)

        ledger = PaperLedgerEntryModel(
            entry_id=uuid4(),
            account_id=acct.account_id,
            order_id=order.order_id,
            trade_id=trade.trade_id,
            idempotency_key=(
                f"ledger-{order.idempotency_key}"
                if filled_before == 0
                else f"ledger-{order.order_id}-{trade.trade_id}"
            ),
            entry_type=entry_type.value,
            instrument_id=price.instrument_id,
            symbol=price.symbol,
            side=order.side,
            quantity=fill_qty,
            reference_price=price.price,
            fill_price=fill_price,
            fees=fees,
            slippage=slippage,
            cash_before=cash_before,
            cash_after=cash_after,
            position_before=pos_before,
            position_after=pos_after,
            realized_pnl=realized_pnl,
            execution_model_version=cost_cfg.model_version,
            executed_at=exec_ts,
        )
        session.add(ledger)
        await session.flush()

        await self._emit_paper_event(
            EventType.PAPER_ORDER_FILLED,
            price.provider_code,
            {"order_id": str(order.order_id), "symbol": order.symbol, "qty": str(fill_qty)},
        )
        await self._emit_paper_event(
            EventType.PAPER_POSITION_UPDATED,
            price.provider_code,
            {"symbol": order.symbol, "position_after": str(pos_after)},
        )
        await self._emit_paper_event(
            EventType.PAPER_PORTFOLIO_UPDATED,
            price.provider_code,
            {"symbol": order.symbol, "execution_model_version": cost_cfg.model_version},
        )
        return True

    @staticmethod
    def _refuse(order: PaperOrderModel, reason: str) -> None:
        # What was filled earlier stays filled; only the rest of the order ends.
        order.status = (
            PaperOrderStatus.CANCELLED if order.filled_quantity > 0 else PaperOrderStatus.REJECTED
        ).value
        order.rejection_reason = reason
        order.updated_at = datetime.now(timezone.utc)

    async def check_open_order(self, *, order_id: UUID, session: AsyncSession) -> bool:
        """Try to fill a waiting order at the latest price. The caller commits if this returns True."""
        self.assert_paper_only_boundary()
        account_id = await session.scalar(
            select(PaperOrderModel.account_id).where(PaperOrderModel.order_id == order_id)
        )
        acct = await self._lock_account(account_id, session)
        order = await session.scalar(
            select(PaperOrderModel)
            .where(PaperOrderModel.order_id == order_id)
            .execution_options(populate_existing=True)
        )
        if order is None or order.status not in OPEN_STATUSES:
            return False  # Filled or cancelled in the meantime.
        side = OrderSide(order.side)
        try:
            price = await self._price_for(
                acct, symbol=order.symbol, exchange=order.exchange, side=side, session=session
            )
        except IFIException:
            return False  # No recent price yet.
        if not price.is_session_open or not self.price_service.is_allowed(price):
            return False

        cost_cfg = TransactionCostConfig()
        remaining = order.quantity - order.filled_quantity
        sim = simulate_order_execution(
            side=side,
            order_type=PaperOrderType(order.order_type),
            quantity=remaining,
            reference_price=price.price,
            limit_price=order.limit_price,
            stop_price=order.stop_price,
            cost_config=cost_cfg,
        )
        if sim.status == PaperOrderStatus.PENDING_TRIGGER:
            return False
        decision = await self._evaluate_risk(
            acct,
            price=price,
            side=side,
            quantity=remaining,
            cost_cfg=cost_cfg,
            session=session,
            order_type=PaperOrderType(order.order_type),
        )
        if "STALE_MARKET_DATA" in decision.triggered_constraints:
            return False  # Older than this user's own limit, so wait for a newer price.
        order.risk_decision = decision.decision.value
        order.risk_evaluation_id = decision.evaluation_id
        if decision.decision != RiskDecisionStatus.APPROVED:
            self._refuse(order, decision.explanation)
            await session.flush()
            await self._emit_paper_event(
                EventType.PAPER_ORDER_REJECTED,
                price.provider_code,
                {"order_id": str(order.order_id), "reason": order.rejection_reason},
            )
            return True
        order.reference_price = price.price
        order.provider_code = price.provider_code
        await self._fill(order, acct, price=price, sim=sim, cost_cfg=cost_cfg, session=session)
        return True

    async def update_position_values(self, *, account_id: UUID, session: AsyncSession) -> int:
        """Value an account's positions at the latest prices. Returns how many changed."""
        acct = await self._lock_account(account_id, session)
        positions = (
            await session.scalars(
                select(PaperPositionModel)
                .where(PaperPositionModel.account_id == account_id)
                .execution_options(populate_existing=True)
            )
        ).all()
        changed = 0
        for pos in positions:
            if pos.quantity == 0:
                continue
            try:
                # A holding is worth what a buyer would pay for it now.
                price = await self._price_for(
                    acct, symbol=pos.symbol, exchange=pos.exchange, side=OrderSide.SELL, session=session
                )
            except IFIException:
                continue
            if price.price == pos.last_reference_price or not self.price_service.is_allowed(price):
                continue
            pos.last_reference_price = price.price
            pos.unrealized_pnl = _q4((price.price - pos.avg_entry_price) * pos.quantity)
            changed += 1
        if changed:
            equity = _q4(acct.cash_balance + sum((p.quantity * p.last_reference_price for p in positions), Decimal("0")))
            acct.peak_equity = max(acct.peak_equity, equity)
            await session.flush()
        return changed

    @staticmethod
    async def _lock_account(account_id: UUID, session: AsyncSession) -> PaperAccountModel:
        """Lock the account row, so two fills cannot spend the same cash."""
        return (
            await session.execute(
                select(PaperAccountModel)
                .where(PaperAccountModel.account_id == account_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    async def list_orders(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession, limit: int = 200
    ) -> list[PaperOrderResponse]:
        await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        rows = await session.scalars(
            select(PaperOrderModel)
            .where(PaperOrderModel.account_id == account_id)
            .order_by(PaperOrderModel.status.in_(OPEN_STATUSES).desc(), PaperOrderModel.created_at.desc())
            .limit(limit)
        )
        return [self._to_order_resp(o) for o in rows]

    async def get_order(
        self, *, order_id: UUID, owner_id: str, session: AsyncSession
    ) -> PaperOrderResponse:
        clean_owner = self._require_owner(owner_id)
        order = (
            await session.execute(select(PaperOrderModel).where(PaperOrderModel.order_id == order_id))
        ).scalar_one_or_none()
        if order is None:
            raise IFIException(
                status_code=404,
                error_code="PAPER_ORDER_NOT_FOUND",
                message=f"Paper order {order_id} not found.",
            )
        await self._get_owned_account(account_id=order.account_id, owner_id=clean_owner, session=session)
        return self._to_order_resp(order)

    async def cancel_order(
        self, *, order_id: UUID, owner_id: str, session: AsyncSession
    ) -> PaperOrderResponse:
        clean_owner = self._require_owner(owner_id)
        order = (
            await session.execute(select(PaperOrderModel).where(PaperOrderModel.order_id == order_id))
        ).scalar_one_or_none()
        if order is None:
            raise IFIException(
                status_code=404,
                error_code="PAPER_ORDER_NOT_FOUND",
                message=f"Paper order {order_id} not found.",
            )
        await self._get_owned_account(account_id=order.account_id, owner_id=clean_owner, session=session)
        await self._lock_account(order.account_id, session)
        await session.refresh(order)
        if order.status in {PaperOrderStatus.FILLED.value, PaperOrderStatus.REJECTED.value, PaperOrderStatus.CANCELLED.value}:
            raise IFIException(
                status_code=400,
                error_code="ORDER_NOT_CANCELLABLE",
                message=f"Order in terminal state '{order.status}' cannot be cancelled.",
            )
        order.status = PaperOrderStatus.CANCELLED.value
        order.updated_at = datetime.now(timezone.utc)
        await session.flush()
        await self._emit_paper_event(
            EventType.PAPER_ORDER_CANCELLED,
            order.provider_code,
            {"order_id": str(order.order_id), "symbol": order.symbol},
        )
        return self._to_order_resp(order)

    async def list_positions(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> list[PaperPositionResponse]:
        await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        rows = (
            await session.execute(
                select(PaperPositionModel).where(PaperPositionModel.account_id == account_id)
            )
        ).scalars().all()
        return [
            PaperPositionResponse(
                symbol=r.symbol,
                instrument_id=r.instrument_id,
                exchange=r.exchange,
                sector=r.sector,
                quantity=r.quantity,
                avg_entry_price=r.avg_entry_price,
                last_reference_price=r.last_reference_price,
                realized_pnl=r.realized_pnl,
                unrealized_pnl=r.unrealized_pnl,
                updated_at=r.updated_at,
            )
            for r in rows
        ]

    async def list_trades(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> list[PaperTradeResponse]:
        await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        rows = (
            await session.execute(
                select(PaperTradeModel)
                .where(PaperTradeModel.account_id == account_id)
                .order_by(PaperTradeModel.executed_at.desc())
            )
        ).scalars().all()
        return [
            PaperTradeResponse(
                trade_id=r.trade_id,
                account_id=r.account_id,
                order_id=r.order_id,
                symbol=r.symbol,
                exchange=r.exchange,
                side=OrderSide(r.side),
                quantity=r.quantity,
                reference_price=r.reference_price,
                fill_price=r.fill_price,
                fees=r.fees,
                slippage=r.slippage,
                realized_pnl=r.realized_pnl,
                execution_model_version=r.execution_model_version,
                executed_at=r.executed_at,
            )
            for r in rows
        ]

    async def list_ledger(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> list[PaperLedgerEntryResponse]:
        await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        rows = (
            await session.execute(
                select(PaperLedgerEntryModel)
                .where(PaperLedgerEntryModel.account_id == account_id)
                .order_by(PaperLedgerEntryModel.id.asc())
            )
        ).scalars().all()
        return [
            PaperLedgerEntryResponse(
                entry_id=r.entry_id,
                account_id=r.account_id,
                order_id=r.order_id,
                trade_id=r.trade_id,
                idempotency_key=r.idempotency_key,
                entry_type=LedgerEntryType(r.entry_type),
                symbol=r.symbol,
                side=r.side,
                quantity=r.quantity,
                reference_price=r.reference_price,
                fill_price=r.fill_price,
                fees=r.fees,
                slippage=r.slippage,
                cash_before=r.cash_before,
                cash_after=r.cash_after,
                position_before=r.position_before,
                position_after=r.position_after,
                realized_pnl=r.realized_pnl,
                execution_model_version=r.execution_model_version,
                executed_at=r.executed_at,
            )
            for r in rows
        ]

    async def reconstruct_portfolio_from_ledger(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> ReconstructedPortfolioResponse:
        acct = await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        entries = (
            await session.execute(
                select(PaperLedgerEntryModel)
                .where(PaperLedgerEntryModel.account_id == account_id)
                .order_by(PaperLedgerEntryModel.id.asc())
            )
        ).scalars().all()
        positions = (
            await session.execute(
                select(PaperPositionModel).where(PaperPositionModel.account_id == account_id)
            )
        ).scalars().all()

        rec_cash = Decimal("0.0000")
        rec_pos: dict[str, Decimal] = {}
        for e in entries:
            if e.entry_type == LedgerEntryType.ACCOUNT_INIT.value:
                rec_cash = _q4(e.cash_after)
            elif e.entry_type == LedgerEntryType.BUY_FILL.value and e.symbol:
                rec_cash = _q4(rec_cash - (e.quantity * e.fill_price + e.fees))
                rec_pos[e.symbol] = rec_pos.get(e.symbol, Decimal("0")) + e.quantity
            elif e.entry_type == LedgerEntryType.SELL_FILL.value and e.symbol:
                rec_cash = _q4(rec_cash + (e.quantity * e.fill_price - e.fees))
                rec_pos[e.symbol] = rec_pos.get(e.symbol, Decimal("0")) - e.quantity

        stored_pos = {p.symbol: p.quantity for p in positions if p.quantity != 0}
        clean_rec_pos = {k: v for k, v in rec_pos.items() if v != 0}
        integrity_ok = (rec_cash == _q4(acct.cash_balance)) and (clean_rec_pos == stored_pos)
        if self.monitoring_service is not None:
            self.monitoring_service.record_paper_order(ledger_integrity_ok=integrity_ok)

        return ReconstructedPortfolioResponse(
            account_id=account_id,
            reconstructed_cash=rec_cash,
            stored_cash=_q4(acct.cash_balance),
            reconstructed_positions=clean_rec_pos,
            stored_positions=stored_pos,
            ledger_entries_count=len(entries),
            integrity_ok=integrity_ok,
        )

    async def get_performance(
        self, *, account_id: UUID, owner_id: str, session: AsyncSession
    ) -> PaperPerformanceResponse:
        acct = await self._get_owned_account(account_id=account_id, owner_id=owner_id, session=session)
        positions = await self.list_positions(account_id=account_id, owner_id=owner_id, session=session)
        trades = await self.list_trades(account_id=account_id, owner_id=owner_id, session=session)
        recon = await self.reconstruct_portfolio_from_ledger(
            account_id=account_id, owner_id=owner_id, session=session
        )

        mv = _q4(sum((p.quantity * p.last_reference_price for p in positions), Decimal("0")))
        upnl = _q4(sum((p.unrealized_pnl for p in positions), Decimal("0")))
        total_eq = _q4(acct.cash_balance + mv)
        total_ret_pct = _q4(((total_eq - acct.initial_capital) / acct.initial_capital) * Decimal("100"))
        peak = max(acct.peak_equity, total_eq, Decimal("1"))
        dd_pct = _q4(max(Decimal("0"), (peak - total_eq) / peak))

        return PaperPerformanceResponse(
            account_id=account_id,
            initial_capital=acct.initial_capital,
            cash_balance=acct.cash_balance,
            market_value=mv,
            total_equity=total_eq,
            realized_pnl=acct.realized_pnl,
            unrealized_pnl=upnl,
            total_return_pct=total_ret_pct,
            peak_equity=peak,
            drawdown_pct=dd_pct,
            trades_count=len(trades),
            open_positions_count=sum(1 for p in positions if p.quantity != 0),
            ledger_integrity_ok=recon.integrity_ok,
        )

    async def _emit_paper_event(
        self, event_type: EventType, provider_code: str, payload: dict[str, Any]
    ) -> None:
        if self.event_backbone is None:
            return
        try:
            stream = (
                "ifi:stream:paper.execution"
                if "order" in event_type.value
                else "ifi:stream:paper.portfolio"
            )
            env = StandardEventEnvelope(
                event_id=f"{event_type.value}-{uuid4().hex[:12]}",
                event_type=event_type.value,
                producer="ifi-paper-execution",
                provider_code=provider_code,
                event_timestamp=datetime.now(timezone.utc),
                idempotency_key=f"{event_type.value}-{payload.get('order_id', uuid4().hex[:8])}",
                payload=payload,
            )
            await self.event_backbone.publish(stream_name=stream, envelope=env)
        except Exception as exc:
            logger.warning("Paper event emission failed (non-blocking): %s", exc)
