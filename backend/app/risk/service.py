"""Service layer for M3.6 Deterministic Risk Management Engine."""

from datetime import datetime, timezone
from decimal import Decimal
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import EventType
from app.entitlements.policy import DataAccessPolicyService
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.monitoring.service import PipelineMonitoringService
from app.risk.engine import compute_portfolio_risk, evaluate_order_risk
from app.risk.enums import RiskDecisionStatus
from app.risk.models import RiskEvaluationRecordModel, RiskLimitConfigModel
from app.risk.schemas import (
    PortfolioRiskMetrics,
    RiskDecision,
    RiskEvaluationRequest,
    RiskLimitsConfig,
    RiskPortfolioContext,
)

logger = logging.getLogger(__name__)


class RiskManagementService:
    """Deterministic risk evaluation, configurable limits, audit persistence, and event emission."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None = None,
        event_backbone: EventBackboneService | None = None,
        monitoring_service: PipelineMonitoringService | None = None,
        session_factory: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.monitoring_service = monitoring_service
        self.session_factory = session_factory
        self._limits_cache: dict[UUID, RiskLimitsConfig] = {}
        self._evaluation_history: list[RiskDecision] = []

    async def get_limits(self, account_id: UUID, session: AsyncSession | None = None) -> RiskLimitsConfig:
        if session is not None:
            row = (
                await session.execute(
                    select(RiskLimitConfigModel).where(RiskLimitConfigModel.account_id == account_id)
                )
            ).scalar_one_or_none()
            if row is not None:
                return RiskLimitsConfig(
                    config_version=row.config_version,
                    max_position_size_pct=row.max_position_size_pct,
                    max_portfolio_exposure_pct=row.max_portfolio_exposure_pct,
                    max_instrument_concentration_pct=row.max_instrument_concentration_pct,
                    max_sector_concentration_pct=row.max_sector_concentration_pct,
                    max_daily_loss_pct=row.max_daily_loss_pct,
                    max_drawdown_pct=row.max_drawdown_pct,
                    max_position_loss_pct=row.max_position_loss_pct,
                    max_open_positions=row.max_open_positions,
                    max_price_staleness_seconds=row.max_price_staleness_seconds,
                    require_market_session=row.require_market_session,
                )
        return self._limits_cache.get(account_id, RiskLimitsConfig())

    async def set_limits(
        self,
        account_id: UUID,
        limits: RiskLimitsConfig,
        session: AsyncSession | None = None,
    ) -> RiskLimitsConfig:
        self._limits_cache[account_id] = limits
        if session is not None:
            row = (
                await session.execute(
                    select(RiskLimitConfigModel).where(RiskLimitConfigModel.account_id == account_id)
                )
            ).scalar_one_or_none()
            if row is None:
                row = RiskLimitConfigModel(
                    account_id=account_id,
                    config_version=limits.config_version,
                    max_position_size_pct=limits.max_position_size_pct,
                    max_portfolio_exposure_pct=limits.max_portfolio_exposure_pct,
                    max_instrument_concentration_pct=limits.max_instrument_concentration_pct,
                    max_sector_concentration_pct=limits.max_sector_concentration_pct,
                    max_daily_loss_pct=limits.max_daily_loss_pct,
                    max_drawdown_pct=limits.max_drawdown_pct,
                    max_position_loss_pct=limits.max_position_loss_pct,
                    max_open_positions=limits.max_open_positions,
                    max_price_staleness_seconds=limits.max_price_staleness_seconds,
                    require_market_session=limits.require_market_session,
                )
                session.add(row)
            else:
                row.config_version = limits.config_version
                row.max_position_size_pct = limits.max_position_size_pct
                row.max_portfolio_exposure_pct = limits.max_portfolio_exposure_pct
                row.max_instrument_concentration_pct = limits.max_instrument_concentration_pct
                row.max_sector_concentration_pct = limits.max_sector_concentration_pct
                row.max_daily_loss_pct = limits.max_daily_loss_pct
                row.max_drawdown_pct = limits.max_drawdown_pct
                row.max_position_loss_pct = limits.max_position_loss_pct
                row.max_open_positions = limits.max_open_positions
                row.max_price_staleness_seconds = limits.max_price_staleness_seconds
                row.require_market_session = limits.require_market_session
            await session.flush()
        return limits

    def compute_portfolio_metrics(self, context: RiskPortfolioContext) -> PortfolioRiskMetrics:
        return compute_portfolio_risk(context)

    async def evaluate(
        self,
        request: RiskEvaluationRequest,
        session: AsyncSession | None = None,
    ) -> RiskDecision:
        account_id = request.order.account_id
        limits = request.limits or await self.get_limits(account_id, session=session)
        portfolio = request.portfolio or RiskPortfolioContext(
            account_id=account_id,
            initial_capital=Decimal("1000000"),
            cash_balance=Decimal("1000000"),
            peak_equity=Decimal("1000000"),
        )
        decision = evaluate_order_risk(
            order=request.order,
            portfolio=portfolio,
            limits=limits,
            policy_service=self.policy_service,
            evaluation_time=request.evaluation_time,
            require_manual_review_above_pct=request.require_manual_review_above_pct,
        )
        self._evaluation_history.append(decision)
        if len(self._evaluation_history) > 1000:
            self._evaluation_history = self._evaluation_history[-1000:]

        if session is not None:
            rec = RiskEvaluationRecordModel(
                evaluation_id=decision.evaluation_id,
                account_id=decision.account_id,
                instrument_id=request.order.instrument_id,
                symbol=decision.symbol,
                side=request.order.side.value,
                quantity=request.order.quantity,
                reference_price=request.order.reference_price,
                decision=decision.decision.value,
                rule_id=decision.rule_id,
                config_version=decision.config_version,
                inputs_evaluated=decision.inputs_evaluated,
                triggered_constraints=decision.triggered_constraints,
                explanation=decision.explanation,
                evaluated_at=decision.timestamp,
            )
            session.add(rec)
            await session.flush()

        if self.monitoring_service is not None:
            self.monitoring_service.record_risk_evaluation(
                rejected=(decision.decision == RiskDecisionStatus.REJECTED)
            )

        await self._emit_risk_events(decision, request)
        return decision

    async def _emit_risk_events(self, decision: RiskDecision, request: RiskEvaluationRequest) -> None:
        if self.event_backbone is None:
            return
        try:
            env = StandardEventEnvelope(
                event_id=f"risk-eval-{decision.evaluation_id}",
                event_type=EventType.RISK_EVALUATION_COMPLETED.value,
                producer="ifi-risk-engine",
                provider_code=request.order.provider_code,
                event_timestamp=decision.timestamp,
                idempotency_key=f"risk-eval-{decision.evaluation_id}",
                payload={
                    "evaluation_id": str(decision.evaluation_id),
                    "symbol": decision.symbol,
                    "decision": decision.decision.value,
                    "rule_id": decision.rule_id,
                    "triggered_constraints": decision.triggered_constraints,
                },
            )
            await self.event_backbone.publish(
                stream_name="ifi:stream:risk.events",
                envelope=env,
            )
            if decision.decision == RiskDecisionStatus.REJECTED:
                breach_env = StandardEventEnvelope(
                    event_id=f"risk-breach-{decision.evaluation_id}",
                    event_type=EventType.RISK_LIMIT_BREACHED.value,
                    producer="ifi-risk-engine",
                    provider_code=request.order.provider_code,
                    event_timestamp=decision.timestamp,
                    idempotency_key=f"risk-breach-{decision.evaluation_id}",
                    payload={
                        "evaluation_id": str(decision.evaluation_id),
                        "symbol": decision.symbol,
                        "triggered_constraints": decision.triggered_constraints,
                    },
                )
                await self.event_backbone.publish(
                    stream_name="ifi:stream:risk.events",
                    envelope=breach_env,
                )
        except Exception as exc:
            logger.warning("Risk event emission failed (non-blocking): %s", exc)
