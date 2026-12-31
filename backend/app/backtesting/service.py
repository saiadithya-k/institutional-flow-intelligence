"""Service layer for M3.7 Backtesting & Market Regime Context."""

from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import EventType
from app.backtesting.engine import run_deterministic_backtest
from app.backtesting.enums import BacktestRunStatus
from app.backtesting.models import (
    BacktestConfigurationModel,
    BacktestEquityPointModel,
    BacktestRegimeObservationModel,
    BacktestRunModel,
    BacktestSignalEvaluationModel,
    BacktestTradeModel,
)
from app.backtesting.regimes import classify_regime_at_bar
from app.backtesting.schemas import (
    BacktestConfigRequest,
    BacktestPerformanceMetrics,
    BacktestRunRequest,
    BacktestRunSummary,
    HistoricalCandleInput,
    RegimeConfig,
    RegimePerformanceGroup,
    SignalEvaluationSummary,
)
from app.backtesting.validation import validate_historical_inputs
from app.core.config import Settings
from app.core.exceptions import IFIException
from app.entitlements.policy import DataAccessPolicyService
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.personal.models import PersonalMarketCandle
from app.market_data.signals.models import MarketFlowSignal
from app.market_data.timeseries.models import MarketCandle
from app.monitoring.service import PipelineMonitoringService

logger = logging.getLogger(__name__)


class BacktestingService:
    """Orchestrates configuration persistence, validation, deterministic execution, and reporting."""

    def __init__(
        self,
        *,
        settings: Settings,
        policy_service: DataAccessPolicyService | None = None,
        event_backbone: EventBackboneService | None = None,
        monitoring_service: PipelineMonitoringService | None = None,
    ) -> None:
        self.settings = settings
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.monitoring_service = monitoring_service

    def assert_research_only_boundary(self) -> None:
        if self.settings.ENABLE_LIVE_TRADING:
            raise IFIException(
                status_code=403,
                error_code="LIVE_TRADING_DISABLED",
                message="Live trading is strictly disabled; backtesting cannot place real orders.",
            )

    async def create_configuration(
        self,
        *,
        req: BacktestConfigRequest,
        session: AsyncSession,
    ) -> BacktestConfigurationModel:
        self.assert_research_only_boundary()
        cfg_id = uuid4()
        model = BacktestConfigurationModel(
            config_id=cfg_id,
            name=req.name,
            market=req.market,
            timeframe=req.timeframe,
            start_time=req.start_time,
            end_time=req.end_time,
            initial_capital=req.initial_capital,
            position_sizing_method=req.position_sizing_method.value,
            config_payload=req.model_dump(mode="json"),
            config_version="3.7.0",
            created_at=datetime.now(timezone.utc),
        )
        session.add(model)
        await session.flush()
        return model

    async def list_configurations(
        self, *, limit: int = 50, offset: int = 0, session: AsyncSession
    ) -> list[dict[str, Any]]:
        rows = (
            await session.execute(
                select(BacktestConfigurationModel)
                .order_by(BacktestConfigurationModel.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            {
                "config_id": str(r.config_id),
                "name": r.name,
                "market": r.market,
                "timeframe": r.timeframe,
                "start_time": r.start_time.isoformat(),
                "end_time": r.end_time.isoformat(),
                "initial_capital": str(r.initial_capital),
                "config_version": r.config_version,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

    async def execute_run(
        self,
        *,
        req: BacktestRunRequest,
        session: AsyncSession,
        owner_user_id: UUID | None = None,
    ) -> BacktestRunSummary:
        self.assert_research_only_boundary()

        # Idempotency guard for duplicate run submission
        existing = (
            await session.execute(
                select(BacktestRunModel).where(BacktestRunModel.idempotency_key == req.idempotency_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.owner_user_id != owner_user_id:
                raise IFIException(
                    status_code=409,
                    error_code="IDEMPOTENCY_KEY_IN_USE",
                    message="This idempotency key is already in use. Choose another one.",
                )
            return self._run_model_to_summary(existing)

        if req.config is not None:
            cfg_model = await self.create_configuration(req=req.config, session=session)
            cfg_obj = req.config
        elif req.config_id is not None:
            cfg_model = (
                await session.execute(
                    select(BacktestConfigurationModel).where(BacktestConfigurationModel.config_id == req.config_id)
                )
            ).scalar_one_or_none()
            if cfg_model is None:
                raise IFIException(
                    status_code=404,
                    error_code="BACKTEST_CONFIG_NOT_FOUND",
                    message=f"Backtest configuration {req.config_id} not found.",
                )
            cfg_obj = BacktestConfigRequest(**cfg_model.config_payload)
        else:
            raise IFIException(
                status_code=400,
                error_code="BACKTEST_CONFIG_REQUIRED",
                message="Either config_id or inline config must be provided.",
            )

        run_id = uuid4()
        started_at = datetime.now(timezone.utc)
        run_model = BacktestRunModel(
            run_id=run_id,
            owner_user_id=owner_user_id,
            config_id=cfg_model.config_id,
            idempotency_key=req.idempotency_key,
            status=BacktestRunStatus.RUNNING.value,
            market=cfg_obj.market,
            timeframe=cfg_obj.timeframe,
            provider_code=req.provider_code,
            is_synthetic=req.is_synthetic,
            data_coverage_pct=0.0,
            quality_warnings=[],
            started_at=started_at,
        )
        session.add(run_model)
        await session.flush()

        await self._emit_event(
            EventType.BACKTEST_RUN_STARTED,
            req.provider_code,
            {"run_id": str(run_id), "market": cfg_obj.market, "timeframe": cfg_obj.timeframe},
        )

        try:
            dataset = validate_historical_inputs(
                candles=req.candles,
                signals=req.signals,
                symbols=cfg_obj.symbols,
                timeframe=cfg_obj.timeframe,
                start_time=cfg_obj.start_time,
                end_time=cfg_obj.end_time,
                provider_code=req.provider_code,
                access_scope=req.access_scope,
                policy_service=self.policy_service,
                max_staleness_seconds=req.max_staleness_seconds,
                reference_now=req.reference_now,
                allow_qualified_run=req.allow_qualified_run,
            )
            out = run_deterministic_backtest(config=cfg_obj, dataset=dataset)
        except Exception as exc:
            run_model.status = BacktestRunStatus.FAILED.value
            run_model.error_message = str(exc)
            run_model.completed_at = datetime.now(timezone.utc)
            await session.flush()
            await self._emit_event(
                EventType.BACKTEST_RUN_FAILED,
                req.provider_code,
                {"run_id": str(run_id), "error": str(exc)},
            )
            raise

        for t in out.trades:
            session.add(BacktestTradeModel(run_id=run_id, **t))
        for eq in out.equity_curve:
            session.add(BacktestEquityPointModel(run_id=run_id, **eq))
        for rg in out.regime_observations:
            session.add(BacktestRegimeObservationModel(run_id=run_id, **rg))
        for se in out.signal_evaluations:
            session.add(BacktestSignalEvaluationModel(run_id=run_id, **se))

        run_model.status = out.status.value
        run_model.data_coverage_pct = out.data_coverage_pct
        run_model.quality_warnings = out.warnings
        run_model.performance_summary = out.performance.model_dump(mode="json")
        run_model.regime_summary = {"groups": [g.model_dump(mode="json") for g in out.regime_breakdown]}
        run_model.signal_summary = out.signal_summary.model_dump(mode="json")
        run_model.completed_at = datetime.now(timezone.utc)
        await session.flush()

        await self._emit_event(
            EventType.BACKTEST_RUN_COMPLETED,
            req.provider_code,
            {
                "run_id": str(run_id),
                "status": run_model.status,
                "total_trades": out.performance.total_trades,
                "is_synthetic": req.is_synthetic,
            },
        )
        return self._run_model_to_summary(run_model)

    @staticmethod
    def _run_model_to_summary(r: BacktestRunModel) -> BacktestRunSummary:
        perf = (
            BacktestPerformanceMetrics(**r.performance_summary)
            if r.performance_summary
            else BacktestPerformanceMetrics()
        )
        reg_groups = [
            RegimePerformanceGroup(**g)
            for g in (r.regime_summary or {}).get("groups", [])
        ]
        sig = (
            SignalEvaluationSummary(**r.signal_summary)
            if r.signal_summary
            else SignalEvaluationSummary()
        )
        return BacktestRunSummary(
            run_id=r.run_id,
            config_id=r.config_id,
            idempotency_key=r.idempotency_key,
            status=BacktestRunStatus(r.status),
            market=r.market,
            timeframe=r.timeframe,
            provider_code=r.provider_code,
            is_synthetic=r.is_synthetic,
            data_coverage_pct=r.data_coverage_pct,
            quality_warnings=list(r.quality_warnings or []),
            performance=perf,
            regime_breakdown=reg_groups,
            signal_summary=sig,
            started_at=r.started_at,
            completed_at=r.completed_at,
        )

    async def get_run(
        self,
        *,
        run_id: UUID,
        session: AsyncSession,
        owner_user_id: UUID | None = None,
        allow_all: bool = False,
    ) -> BacktestRunSummary:
        r = (
            await session.execute(select(BacktestRunModel).where(BacktestRunModel.run_id == run_id))
        ).scalar_one_or_none()
        if r is None:
            raise IFIException(
                status_code=404,
                error_code="BACKTEST_RUN_NOT_FOUND",
                message=f"Backtest run {run_id} not found.",
            )
        if not allow_all and owner_user_id is not None and r.owner_user_id is not None and r.owner_user_id != owner_user_id:
            raise IFIException(
                status_code=403,
                error_code="BACKTEST_ACCESS_DENIED",
                message="Caller is not authorized to access this backtest run.",
            )
        return self._run_model_to_summary(r)

    async def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        session: AsyncSession,
        owner_user_id: UUID | None = None,
        allow_all: bool = False,
    ) -> list[BacktestRunSummary]:
        stmt = select(BacktestRunModel)
        if not allow_all and owner_user_id is not None:
            stmt = stmt.where(BacktestRunModel.owner_user_id == owner_user_id)
        rows = (
            await session.execute(
                stmt.order_by(BacktestRunModel.started_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return [self._run_model_to_summary(r) for r in rows]

    async def list_trades(
        self, *, run_id: UUID, limit: int = 100, offset: int = 0, session: AsyncSession
    ) -> list[dict[str, Any]]:
        await self.get_run(run_id=run_id, session=session)
        rows = (
            await session.execute(
                select(BacktestTradeModel)
                .where(BacktestTradeModel.run_id == run_id)
                .order_by(BacktestTradeModel.id.asc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            {
                "trade_id": str(t.trade_id),
                "symbol": t.symbol,
                "side": t.side,
                "order_type": t.order_type,
                "status": t.status,
                "quantity": str(t.quantity),
                "signal_timestamp": t.signal_timestamp.isoformat(),
                "execution_timestamp": t.execution_timestamp.isoformat(),
                "reference_price": str(t.reference_price),
                "fill_price": str(t.fill_price) if t.fill_price is not None else None,
                "fees": str(t.fees),
                "slippage": str(t.slippage),
                "realized_pnl": str(t.realized_pnl),
                "holding_bars": t.holding_bars,
                "regime_at_entry": t.regime_at_entry,
                "rejection_reason": t.rejection_reason,
            }
            for t in rows
        ]

    async def list_equity_curve(
        self, *, run_id: UUID, limit: int = 500, offset: int = 0, session: AsyncSession
    ) -> list[dict[str, Any]]:
        await self.get_run(run_id=run_id, session=session)
        rows = (
            await session.execute(
                select(BacktestEquityPointModel)
                .where(BacktestEquityPointModel.run_id == run_id)
                .order_by(BacktestEquityPointModel.id.asc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            {
                "timestamp": p.timestamp.isoformat(),
                "cash": str(p.cash),
                "market_value": str(p.market_value),
                "equity": str(p.equity),
                "drawdown_pct": p.drawdown_pct,
                "regime": p.regime,
            }
            for p in rows
        ]

    async def list_regimes(
        self, *, run_id: UUID, limit: int = 500, offset: int = 0, session: AsyncSession
    ) -> list[dict[str, Any]]:
        await self.get_run(run_id=run_id, session=session)
        rows = (
            await session.execute(
                select(BacktestRegimeObservationModel)
                .where(BacktestRegimeObservationModel.run_id == run_id)
                .order_by(BacktestRegimeObservationModel.id.asc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            {
                "symbol": r.symbol,
                "timestamp": r.timestamp.isoformat(),
                "regime": r.regime,
                "config_version": r.config_version,
                "inputs": r.inputs,
                "explanation": r.explanation,
            }
            for r in rows
        ]

    async def list_signal_evaluations(
        self, *, run_id: UUID, limit: int = 500, offset: int = 0, session: AsyncSession
    ) -> list[dict[str, Any]]:
        await self.get_run(run_id=run_id, session=session)
        rows = (
            await session.execute(
                select(BacktestSignalEvaluationModel)
                .where(BacktestSignalEvaluationModel.run_id == run_id)
                .order_by(BacktestSignalEvaluationModel.id.asc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            {
                "symbol": s.symbol,
                "signal_timestamp": s.signal_timestamp.isoformat(),
                "direction": s.direction,
                "strength_score": s.strength_score,
                "confidence": s.confidence,
                "regime": s.regime,
                "forward_returns": s.forward_returns,
                "directional_hit": s.directional_hit,
            }
            for s in rows
        ]

    async def get_instrument_coverage(self, *, session: AsyncSession) -> dict[str, Any]:
        # The note below promises that test data is never counted as market history.
        genuine = ~(MarketCandle.source_type.icontains("SYNTHETIC") | MarketCandle.entitlement_tier.icontains("SYNTHETIC"))
        shared_candles = (
            await session.execute(select(func.count()).select_from(MarketCandle).where(genuine))
        ).scalar_one()
        personal_candles = (await session.execute(select(func.count()).select_from(PersonalMarketCandle))).scalar_one()
        shared_signals = (await session.execute(select(func.count()).select_from(MarketFlowSignal))).scalar_one()
        return {
            "shared_market_candles": int(shared_candles),
            "personal_market_candles": int(personal_candles),
            "shared_flow_signals": int(shared_signals),
            "genuine_historical_data_available": (shared_candles > 0 or personal_candles > 0),
            "note": "Counts reflect actual persisted PostgreSQL rows; synthetic fixtures are never counted as genuine history.",
        }

    def analyze_regimes_stateless(
        self,
        *,
        candles: list[HistoricalCandleInput],
        regime_config: RegimeConfig | None = None,
    ) -> list[dict[str, Any]]:
        cfg = regime_config or RegimeConfig()
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        out: list[dict[str, Any]] = []
        for i, c in enumerate(sorted_c):
            reg, inputs, expl = classify_regime_at_bar(sorted_c[: i + 1], cfg)
            out.append(
                {
                    "symbol": c.symbol,
                    "timestamp": c.close_time.isoformat(),
                    "regime": reg.value,
                    "config_version": cfg.config_version,
                    "inputs": inputs,
                    "explanation": expl,
                }
            )
        return out

    async def _emit_event(
        self, event_type: EventType, provider_code: str, payload: dict[str, Any]
    ) -> None:
        if self.event_backbone is None:
            return
        try:
            env = StandardEventEnvelope(
                event_id=f"{event_type.value}-{payload.get('run_id', uuid4().hex[:8])}",
                event_type=event_type.value,
                producer="ifi-backtesting-engine",
                provider_code=provider_code,
                event_timestamp=datetime.now(timezone.utc),
                idempotency_key=f"{event_type.value}-{payload.get('run_id', uuid4().hex[:8])}",
                payload=payload,
            )
            await self.event_backbone.publish(
                stream_name="ifi:stream:backtesting.events",
                envelope=env,
            )
        except Exception as exc:
            logger.warning("Backtesting event emission failed (non-blocking): %s", exc)
