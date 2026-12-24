"""Real handlers for the 10 pipeline stages. Each one calls the existing service for that stage.

Every trade is checked, classified, saved and added to its time windows. The later stages
(detection to signals) run only when a window closes. That happens when the first trade of the next
window arrives or, if the instrument goes quiet, on a timer shortly after the window ends. So signals
never come from a half-finished window.
"""

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
from typing import Any, TypeVar

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.entitlements.enums import DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessPolicyService
from app.market_data.aggregation.schemas import CompanyFlowInput
from app.market_data.aggregation.service import SectorMarketAggregationService
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.confirmation.timeframe_groups import SUPPORTED_TIMEFRAMES
from app.market_data.flow.aggregation import BASELINE_TRADES
from app.market_data.flow.analytics_service import OrderFlowAnalyticsService
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow.schemas import (
    MarketFlowAggregateSchema,
    RawTradeInput,
    TradeFlowClassificationResult,
)
from app.market_data.flow.service import TradeFlowClassificationService
from app.market_data.flow_scoring.schemas import FlowScoringInput, FlowStrengthScoreResult
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.schemas import DetectionInputContract
from app.market_data.institutional.service import InstitutionalActivityService
from app.market_data.leaderboards.enums import (
    CompanyLeaderboardCategory,
    SectorLeaderboardCategory,
)
from app.market_data.leaderboards.schemas import CompanyRankingCandidate, SectorRankingCandidate
from app.market_data.leaderboards.service import LeaderboardRankingService
from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import PipelineExecutionContext
from app.market_data.orchestration.stage_registry import (
    PermanentStageError,
    StageNotApplicable,
    StageRegistry,
)
from app.market_data.orchestration.state_store import PIPELINE_PROVENANCE_KEY, HeldResults, save_state
from app.market_data.quality.enums import MarketSessionState, ValidationOutcome
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.market_data.quality.schemas import NormalizedQuoteObservation
from app.market_data.signals.schemas import FlowSignalRecord, SignalEvaluationInput
from app.market_data.signals.service import InstitutionalFlowSignalService

RUN_SESSION_KEY = "__run_session__"
# `HeldResults` that collects what this run would save, and the function that saves its trades.
RUN_HELD_KEY = "__run_held__"
RUN_SAVE_TRADES_KEY = "__run_save_trades__"
# Set only by `IntelligencePipelineService.close_quiet_windows`, never by an event.
WINDOW_CLOSE_KEY = "__window_close__"
INTERNAL_KEYS = (RUN_SESSION_KEY, RUN_HELD_KEY, RUN_SAVE_TRADES_KEY, WINDOW_CLOSE_KEY)
SYNTHETIC_FLAG = "is_synthetic_test"

HISTORY_WINDOWS = 60
MAX_CLOSE_ATTEMPTS = 10
CLOSE_RETRY_DELAY = timedelta(seconds=30)

_ACCEPTED = (ValidationOutcome.ACCEPTED, ValidationOutcome.ACCEPTED_WITH_WARNINGS)
_CLOSED_SESSIONS = (MarketSessionState.CLOSED, MarketSessionState.HOLIDAY)
_QUOTE_FIELDS = ("ltp", "bid_price", "ask_price")

_WindowKey = tuple[str, str, str]  # provider, instrument, timeframe
_S = TypeVar("_S")


@dataclass
class _OpenWindow:
    window_start: datetime
    window_end: datetime
    exchange: str = ""
    currency: str = ""
    closed: bool = False  # Already analyzed by the timer. A later trade in it opens it again.
    failed_closes: int = 0
    retry_at: datetime | None = None
    quality_total: float = 0.0
    trade_count: int = 0
    session_valid: bool = True

    def add(self, quality_score: float, session_valid: bool) -> None:
        self.quality_total += quality_score
        self.trade_count += 1
        self.session_valid = session_valid


@dataclass
class _ClosedWindow:
    aggregate: MarketFlowAggregateSchema
    quality_score: float  # 0-1 average over the window's trades
    session_valid: bool


@dataclass
class WindowClose:
    """Windows of one instrument that ended without a newer trade to close them."""

    provider_code: str
    provider_instrument_key: str
    instrument_id: int | None
    market: str
    exchange: str
    currency: str
    windows: list[_ClosedWindow]
    data_classification: DataClassification

    @property
    def cutoff(self) -> datetime:
        return max(w.aggregate.window_end for w in self.windows)

    @property
    def event_id(self) -> str:
        # The trade count makes a window that got another trade a new event.
        parts = f"{self.provider_code}|{self.provider_instrument_key}|" + ",".join(
            f"{a.timeframe}@{a.window_start.isoformat()}#{a.total_trade_count}"
            for a in (w.aggregate for w in self.windows)
        )
        digest = hashlib.sha256(parts.encode()).hexdigest()[:24]
        return f"window-close:{digest}"


@dataclass
class _WindowResult:
    closed: _ClosedWindow
    contract: DetectionInputContract
    history: list[DetectionInputContract]
    trades: list[TradeFlowClassificationResult]
    candidate: Any
    evidence: list[Any]


@dataclass
class PipelineEngines:
    """The stage services that share one set of in-memory state."""

    quality: MarketDataQualityEngine
    trade_flow: TradeFlowClassificationService
    order_flow: OrderFlowAnalyticsService
    institutional: InstitutionalActivityService
    flow_strength: FlowStrengthScoringService
    confirmation: MultiTimeframeConfirmationService
    aggregation: SectorMarketAggregationService
    leaderboard: LeaderboardRankingService
    signals: InstitutionalFlowSignalService
    # Test trades are refused unless this is set, so they cannot reach real data.
    allow_synthetic: bool = False
    open_windows: dict[_WindowKey, _OpenWindow] = field(default_factory=dict)

    @classmethod
    def create(
        cls, policy_service: DataAccessPolicyService | None, *, allow_synthetic: bool = False
    ) -> "PipelineEngines":
        """Build engines with their own empty state, for example for one historical replay."""
        quality = MarketDataQualityEngine()
        return cls(
            quality=quality,
            trade_flow=TradeFlowClassificationService(
                policy_service=policy_service, quality_engine=quality
            ),
            order_flow=OrderFlowAnalyticsService(policy_service=policy_service),
            institutional=InstitutionalActivityService(policy_service=policy_service),
            flow_strength=FlowStrengthScoringService(policy_service=policy_service),
            confirmation=MultiTimeframeConfirmationService(policy_service=policy_service),
            aggregation=SectorMarketAggregationService(policy_service=policy_service),
            leaderboard=LeaderboardRankingService(policy_service=policy_service),
            signals=InstitutionalFlowSignalService(policy_service=policy_service),
            allow_synthetic=allow_synthetic,
        )

    def track_window(
        self,
        agg: MarketFlowAggregateSchema,
        *,
        quality_score: float,
        session_valid: bool,
        exchange: str = "",
        currency: str = "",
    ) -> _ClosedWindow | None:
        """Record a trade in its window. Returns the previous window if this trade closed it."""
        key = (agg.provider_code, agg.provider_instrument_key, agg.timeframe)
        current = self.open_windows.get(key)
        closed: _ClosedWindow | None = None
        if current is None or agg.window_start > current.window_start:
            if current is not None and not current.closed:
                closed = self._finish(key, current)
            current = _OpenWindow(window_start=agg.window_start, window_end=agg.window_end)
            self.open_windows[key] = current
        if agg.window_start == current.window_start:
            current.closed = False
        current.exchange = exchange or current.exchange
        current.currency = currency or current.currency
        current.add(quality_score, session_valid)
        return closed

    def _finish(self, key: _WindowKey, window: _OpenWindow) -> _ClosedWindow | None:
        provider, instrument, timeframe = key
        final = self.order_flow.aggregator.finalize_window(
            provider_code=provider,
            instrument_key=instrument,
            timeframe=timeframe,
            window_start=window.window_start,
        )
        if final is None:
            return None
        return _ClosedWindow(
            aggregate=final,
            quality_score=window.quality_total / max(1, window.trade_count),
            session_valid=window.session_valid,
        )

    def take_quiet_windows(self, before: datetime) -> list[WindowClose]:
        """Close every window that ended by `before`, grouped by instrument, shortest window first."""
        found: dict[tuple[str, str], WindowClose] = {}
        for key, window in self.open_windows.items():
            if window.closed or window.window_end > before:
                continue
            if window.retry_at is not None and window.retry_at > before:
                continue
            window.closed = True
            done = self._finish(key, window)
            if done is None:
                continue
            agg = done.aggregate
            group = found.setdefault(
                key[:2],
                WindowClose(
                    provider_code=agg.provider_code,
                    provider_instrument_key=agg.provider_instrument_key,
                    instrument_id=agg.instrument_id,
                    market=agg.market,
                    exchange=window.exchange,
                    currency=window.currency,
                    windows=[],
                    data_classification=agg.data_classification,
                ),
            )
            group.windows.append(done)
        for group in found.values():
            group.windows.sort(key=lambda w: SUPPORTED_TIMEFRAMES.index(w.aggregate.timeframe))
        return sorted(found.values(), key=lambda c: c.cutoff)

    def retry_close(self, close: WindowClose, *, before: datetime) -> None:
        """Let a failed close run again later, a limited number of times."""
        for item in close.windows:
            agg = item.aggregate
            window = self.open_windows.get((agg.provider_code, agg.provider_instrument_key, agg.timeframe))
            if window is None or window.window_start != agg.window_start:
                continue
            window.failed_closes += 1
            window.closed = window.failed_closes >= MAX_CLOSE_ATTEMPTS
            window.retry_at = before + CLOSE_RETRY_DELAY * window.failed_closes

    def mark_analyzed(self, key: _WindowKey, window_start: datetime) -> None:
        """Tell a restored engine that a window was already analyzed before the restart."""
        window = self.open_windows.get(key)
        if window is not None and window.window_start == window_start:
            window.closed = True
            self._finish(key, window)

    def restore_trade(
        self,
        trade: TradeFlowClassificationResult,
        *,
        market: str,
        quality_score: float,
        session_valid: bool,
        currency: str = "",
    ) -> None:
        """Put a saved trade back into its windows without re-running the later stages."""
        for tf in SUPPORTED_TIMEFRAMES:
            agg = self.order_flow.aggregator.ingest_trade(trade, timeframe=tf, market=market)
            if agg is not None:
                self.track_window(
                    agg,
                    quality_score=quality_score,
                    session_valid=session_valid,
                    exchange=trade.exchange,
                    currency=currency,
                )
        self.trade_flow.remember(trade)
        self.quality.sequence_tracker.evaluate(
            provider_code=trade.provider_code,
            instrument_key=trade.provider_instrument_key,
            source_timestamp_utc=trade.source_timestamp,
        )


def _bind(service: _S, bag: dict[str, Any]) -> tuple[_S, bool]:
    """Return a view of a shared service that uses this run's session, and whether to save.

    The copy shares the service's engine. Setting `session` on the shared service itself would
    leak one run's session into another.
    """
    session: AsyncSession | None = bag.get(RUN_SESSION_KEY)
    if session is None:
        return service, False
    bound = copy.copy(service)
    bound.session = session  # type: ignore[attr-defined]
    return bound, True


async def _save(bag: dict[str, Any], items: list[Any]) -> None:
    session: AsyncSession | None = bag.get(RUN_SESSION_KEY)
    held: HeldResults | None = bag.get(RUN_HELD_KEY)
    if held is not None:
        held.add_state(i for i in items if not isinstance(i, FlowSignalRecord))
        # A user can acknowledge a signal at any time, so an older held copy must not overwrite it.
        items = [i for i in items if isinstance(i, FlowSignalRecord)]
    if session is not None:
        await save_state(session, items)


def _first(payload: dict[str, Any], *names: str) -> Any:
    return next((payload[n] for n in names if payload.get(n) is not None), None)


def _is_personal(ctx: PipelineExecutionContext) -> bool:
    return (
        ctx.data_classification == DataClassification.PERSONAL_RESTRICTED
        or ctx.access_scope == DataAccessScope.PERSONAL
    )


def _to_contract(
    agg: MarketFlowAggregateSchema, *, exchange: str, currency: str
) -> DetectionInputContract:
    shared = {
        n: getattr(agg, n)
        for n in DetectionInputContract.model_fields
        if n in MarketFlowAggregateSchema.model_fields
    }
    return DetectionInputContract(
        **shared,
        exchange=exchange,
        currency=currency,
        cumulative_volume_delta=agg.cvd_volume,
        cumulative_trade_value_delta=agg.cvd_value,
        aggregate_status=agg.status,
    )


class _EngineStages:
    def __init__(self, engines: PipelineEngines) -> None:
        self.e = engines

    async def ingestion(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        """Parse the event. Provider, scope and classification come from the context, not the payload."""
        if bag.get(WINDOW_CLOSE_KEY) is not None:
            return {"kind": "window_close"}
        if bag.get(SYNTHETIC_FLAG) and not self.e.allow_synthetic:
            raise PermanentStageError("Test trades are not accepted by this pipeline.")

        price = _first(bag, "trade_price", "price")
        quantity = _first(bag, "trade_quantity", "quantity")
        key = _first(bag, "provider_instrument_key", "instrument") or ctx.provider_instrument_key
        source_ts = _first(bag, "source_timestamp", "trade_timestamp") or ctx.event_timestamp
        # Replayed events are old by design, so they are not judged by today's clock.
        received = _first(bag, "received_timestamp") or (
            source_ts if bag.get("is_replay") else ctx.processing_timestamp
        )
        common = {
            "provider_code": ctx.provider_code.strip().upper(),
            "instrument_id": ctx.instrument_id,
            "provider_instrument_key": key,
            "received_timestamp": received,
            "data_classification": ctx.data_classification,
            "entitlement_reference": bag.get("entitlement_reference"),
        }

        cap = get_provider_trade_capability(ctx.provider_code)
        if cap is None or not cap.trade_level_supported:
            if not any(bag.get(f) is not None for f in _QUOTE_FIELDS):
                return {"kind": "other"}
            extra = {
                n: bag[n]
                for n in ("bid_quantity", "ask_quantity", "ltq", "volume_traded_today", "depth")
                if bag.get(n) is not None
            }
            quote = self._parse(
                NormalizedQuoteObservation,
                **common,
                **extra,
                **{f: bag.get(f) for f in _QUOTE_FIELDS},
                exchange_code=ctx.exchange,
                segment=str(bag.get("segment") or ctx.exchange),
                feed_mode=str(bag.get("feed_mode") or "ltpc"),
                sequence_id=bag.get("sequence_id"),
                source_timestamp_utc=source_ts,
            )
            return {"kind": "quote", "quote": quote}

        if price is None and quantity is None:
            return {"kind": "other"}
        if price is None or quantity is None:
            raise PermanentStageError("Trade event needs both a price and a quantity.")
        if not key or key == "MARKET_WIDE":
            raise PermanentStageError("Trade event does not name an instrument.")
        optional = {
            n: bag[n]
            for n in (
                "source_sequence",
                "exchange_trade_id",
                "explicit_aggressor_side",
                "is_buyer_maker",
                "bid_price_at_trade",
                "ask_price_at_trade",
                "quote_timestamp",
                "feed_mode",
            )
            if bag.get(n) is not None
        }
        if "exchange_trade_id" in optional:
            optional["exchange_trade_id"] = str(optional["exchange_trade_id"])
        trade = self._parse(
            RawTradeInput,
            **common,
            **optional,
            exchange=ctx.exchange,
            source_timestamp=source_ts,
            trade_price=price,
            trade_quantity=quantity,
            currency=str(bag.get("currency") or ctx.currency),
            provenance_metadata={
                **dict(bag.get("provenance_metadata") or {}),
                "event_id": ctx.event_id,
                **({SYNTHETIC_FLAG: True} if bag.get(SYNTHETIC_FLAG) else {}),
            },
        )
        return {"kind": "trade", "trade": trade}

    @staticmethod
    def _parse(model: Any, **values: Any) -> Any:
        try:
            return model(**values)
        except ValidationError as exc:
            fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
            raise PermanentStageError(f"Invalid event fields: {', '.join(fields)}") from exc

    async def data_quality(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        if _is_personal(ctx):
            # The engines and several of their tables are shared, so personal trades stay out. This
            # includes the quality check: it would report the same shared trade as a duplicate.
            raise StageNotApplicable("Personal trade flow is not run through the shared engines.")
        event = bag[PipelineStageName.INGESTION_EVENT.value]
        if event["kind"] == "window_close":
            return {"result": None}  # Its trades were checked when they arrived.
        if event["kind"] == "other":
            raise StageNotApplicable("Event carries no trade or quote to check.")
        if event["kind"] == "quote":
            result = self.e.quality.validate_quote(event["quote"])
        else:
            try:
                result = self.e.trade_flow.assess_quality(event["trade"])
            except ValueError as exc:
                raise PermanentStageError(str(exc)) from exc
        return {"result": result}

    async def classification(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        close: WindowClose | None = bag.get(WINDOW_CLOSE_KEY)
        if close is not None:
            return {"trade": None, "currency": close.currency}
        quality = bag[PipelineStageName.DATA_QUALITY.value]["result"]
        if quality.outcome not in _ACCEPTED:
            reasons = ", ".join(r.value for r in quality.reason_codes)
            raise StageNotApplicable(f"Trade not used, quality check said {quality.outcome.value}: {reasons}")

        raw: RawTradeInput = bag[PipelineStageName.INGESTION_EVENT.value]["trade"]
        session_valid = quality.session_state not in _CLOSED_SESSIONS
        raw = raw.model_copy(
            update={
                "provenance_metadata": {
                    **raw.provenance_metadata,
                    PIPELINE_PROVENANCE_KEY: {
                        "market": ctx.market.strip().upper(),
                        "quality_score": quality.quality_score / 100.0,
                        "session_valid": session_valid,
                        "currency": raw.currency.strip().upper(),
                    },
                }
            }
        )
        svc, persist = _bind(self.e.trade_flow, bag)
        if persist and bag.get(RUN_HELD_KEY) is not None:
            svc.row_buffer = bag[RUN_HELD_KEY].trades
        trade = await svc.process_trade(
            raw,
            requested_scope=ctx.access_scope,
            persist=persist,
            publish_event=False,
            quality_result=quality,
        )
        if trade is None:
            raise StageNotApplicable("Trade was not classified.")
        return {
            "trade": trade,
            "currency": raw.currency.strip().upper(),
            "quality_score": quality.quality_score / 100.0,
            "session_valid": session_valid,
        }

    async def order_flow(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        close: WindowClose | None = bag.get(WINDOW_CLOSE_KEY)
        if close is not None:
            return {"closed": close.windows, "cutoff": close.cutoff}
        classified = bag[PipelineStageName.TRADE_CLASSIFICATION.value]
        svc, _ = _bind(self.e.order_flow, bag)
        closed: list[_ClosedWindow] = []
        cutoff: datetime | None = None
        for tf in SUPPORTED_TIMEFRAMES:
            agg = await svc.process_classified_trade(
                classified["trade"],
                timeframe=tf,
                market=ctx.market.strip().upper(),
                requested_scope=ctx.access_scope,
                # Open windows can be rebuilt from the saved trades. The next stage saves closed ones.
                persist=False,
                publish_event=False,
            )
            if agg is None:
                raise StageNotApplicable("Trade was already counted.")
            # Start of the current shortest window: everything before it is complete.
            cutoff = agg.window_start if cutoff is None else max(cutoff, agg.window_start)
            done = self.e.track_window(
                agg,
                quality_score=classified["quality_score"],
                session_valid=classified["session_valid"],
                exchange=ctx.exchange,
                currency=classified["currency"],
            )
            if done is not None:
                closed.append(done)
        return {"closed": closed, "cutoff": cutoff}

    async def detection(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        flow = bag[PipelineStageName.ORDER_FLOW_ANALYTICS.value]
        if not flow["closed"]:
            raise StageNotApplicable("No time window closed on this trade.")
        if bag.get(RUN_SAVE_TRADES_KEY) is not None:
            await bag[RUN_SAVE_TRADES_KEY]()  # A window is never saved before its trades.
        # Saved here, not in the previous stage: that stage counts the trade, so it cannot be retried.
        order_flow, persist = _bind(self.e.order_flow, bag)
        if persist:
            for item in flow["closed"]:
                await order_flow.save_aggregate(item.aggregate)
        currency = bag[PipelineStageName.TRADE_CLASSIFICATION.value]["currency"]
        aggregator = self.e.order_flow.aggregator
        svc, persist = _bind(self.e.institutional, bag)
        results: list[_WindowResult] = []
        for item in flow["closed"]:
            agg = item.aggregate
            past = aggregator.list_aggregates(
                instrument_key=agg.provider_instrument_key,
                provider_code=agg.provider_code,
                timeframe=agg.timeframe,
                end_time=agg.window_start,
            )[-HISTORY_WINDOWS:]
            history = [_to_contract(w, exchange=ctx.exchange, currency=currency) for w in past]
            surge = self.e.order_flow.surge_analyzer.compute_surge(agg, past, as_of=agg.window_end)
            contract = _to_contract(agg, exchange=ctx.exchange, currency=currency).model_copy(
                update={
                    "previous_close": past[-1].close_price if past else None,
                    "volume_surge_ratio": surge.volume_ratio,
                    "baseline_sample_count": surge.baseline_sample_count,
                }
            )
            trades = aggregator.trades_in(agg)
            baseline = [t for w in past for t in aggregator.trades_in(w)][-BASELINE_TRADES:]
            candidate, evidence = await svc.process_window(
                current=contract,
                historical_windows=history,
                recent_trades=trades,
                baseline_trades=baseline,
                requested_scope=ctx.access_scope,
                persist=persist,
                publish_event=False,
            )
            results.append(_WindowResult(item, contract, history, trades, candidate, evidence))
        expired = await svc.expire_inactive(now=flow["cutoff"], persist=persist)
        await _save(bag, [r.candidate for r in results if r.candidate is not None] + expired)
        return {"windows": results}

    async def scoring(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        svc, persist = _bind(self.e.flow_strength, bag)
        scores: list[FlowStrengthScoreResult] = []
        for w in bag[PipelineStageName.INSTITUTIONAL_DETECTION.value]["windows"]:
            confidence = [t.confidence_score for t in w.trades]
            scores.append(
                await svc.score_window(
                    scoring_input=FlowScoringInput(
                        aggregate=w.contract,
                        evidence=w.evidence,
                        candidate=w.candidate,
                        quality_score=min(1.0, max(0.0, w.closed.quality_score)),
                        session_valid=w.closed.session_valid,
                        classification_confidence=(
                            sum(confidence) / len(confidence) if confidence else 0.0
                        ),
                        candidate_lifecycle_status=(
                            w.candidate.lifecycle_status if w.candidate else None
                        ),
                    ),
                    historical_windows=w.history,
                    requested_scope=ctx.access_scope,
                    persist=persist,
                    publish_event=False,
                )
            )
        await _save(bag, scores)
        return {"scores": scores}

    async def confirm(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        score = bag[PipelineStageName.FLOW_STRENGTH_SCORING.value]["scores"][0]
        svc, persist = _bind(self.e.confirmation, bag)
        latest = [
            s
            for s in self.e.flow_strength.engine.get_instrument_scores(score.provider_instrument_key)
            if s.provider_code == score.provider_code
        ]
        result = await svc.evaluate_confirmation(
            provider_code=score.provider_code,
            instrument_key=score.provider_instrument_key,
            market=score.market,
            exchange=score.exchange,
            scores=latest,
            evaluation_cutoff=bag[PipelineStageName.ORDER_FLOW_ANALYTICS.value]["cutoff"],
            instrument_id=score.instrument_id,
            data_classification=score.data_classification,
            entitlement_reference=score.entitlement_reference,
            requested_scope=ctx.access_scope,
            persist=persist,
            publish_event=False,
        )
        await _save(bag, [result])
        return {"confirmation": result}

    def _peers(self, score: FlowStrengthScoreResult, cutoff: datetime) -> list[FlowStrengthScoreResult]:
        """Latest comparable scores for the market, leaving out instruments that stopped trading."""
        max_age = self.e.confirmation.engine.config.max_age_seconds[score.timeframe]
        return [
            s
            for s in self.e.flow_strength.engine.list_latest_scores()
            if s.provider_code == score.provider_code
            and s.market == score.market
            and s.currency == score.currency
            and s.timeframe == score.timeframe
            and s.data_classification != DataClassification.PERSONAL_RESTRICTED
            and 0 <= (cutoff - s.window_end).total_seconds() <= max_age
        ]

    def _confirmation_for(self, s: FlowStrengthScoreResult) -> Any:
        found = self.e.confirmation.engine.get_instrument_latest(s.provider_instrument_key)
        return next((c for c in found if c.provider_code == s.provider_code), None)

    async def aggregate(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        cutoff = bag[PipelineStageName.ORDER_FLOW_ANALYTICS.value]["cutoff"]
        svc, persist = _bind(self.e.aggregation, bag)
        engine = self.e.aggregation.engine
        out: dict[str, dict[str, Any]] = {}
        for score in bag[PipelineStageName.FLOW_STRENGTH_SCORING.value]["scores"]:
            tf = score.timeframe
            before = {
                s.sector_id: s.sector_net_directional_bias
                for s in engine.list_sectors()
                if (s.provider_code, s.market, s.timeframe) == (score.provider_code, score.market, tf)
            }
            market_before = next(
                (
                    m.market_net_directional_bias
                    for m in engine.get_market(score.market)
                    if m.provider_code == score.provider_code and m.timeframe == tf
                ),
                None,
            )
            result = await svc.evaluate_market(
                provider_code=score.provider_code,
                market=score.market,
                currency=score.currency,
                timeframe=tf,
                company_inputs=[
                    CompanyFlowInput(
                        score=s,
                        confirmation=self._confirmation_for(s),
                        provider_instrument_key=s.provider_instrument_key,
                        provider_code=s.provider_code,
                        market=s.market,
                        currency=s.currency,
                        timeframe=s.timeframe,
                        data_classification=s.data_classification,
                    )
                    for s in self._peers(score, cutoff)
                ],
                evaluation_cutoff=cutoff,
                data_classification=score.data_classification,
                entitlement_reference=score.entitlement_reference,
                requested_scope=ctx.access_scope,
                persist=persist,
                publish_event=False,
            )
            out[tf] = {"market": result, "sector_bias_before": before, "market_bias_before": market_before}
        await _save(
            bag,
            [i for o in out.values() for i in (o["market"], *o["market"].sector_results)],
        )
        return {"by_timeframe": out}

    async def rank(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        cutoff = bag[PipelineStageName.ORDER_FLOW_ANALYTICS.value]["cutoff"]
        aggregates = bag[PipelineStageName.SECTOR_MARKET_AGGREGATION.value]["by_timeframe"]
        registry = self.e.aggregation.engine.classification_registry
        svc, persist = _bind(self.e.leaderboard, bag)
        held: HeldResults | None = bag.get(RUN_HELD_KEY)
        snapshots: list[Any] = []
        for score in bag[PipelineStageName.FLOW_STRENGTH_SCORING.value]["scores"]:
            common = {
                "provider_code": score.provider_code,
                "market": score.market,
                "currency": score.currency,
                "timeframe": score.timeframe,
                "evaluation_cutoff": cutoff,
                "data_classification": score.data_classification,
                "entitlement_reference": score.entitlement_reference,
                "requested_scope": ctx.access_scope,
                "persist": persist and held is None,
                "publish_event": False,
            }
            companies = []
            for s in self._peers(score, cutoff):
                sector = registry.resolve_as_of(
                    provider_instrument_key=s.provider_instrument_key, market=s.market, as_of=cutoff
                )
                companies.append(
                    CompanyRankingCandidate(
                        score=s,
                        confirmation=self._confirmation_for(s),
                        sector_id=sector.sector_id if sector else None,
                        sector_name=sector.sector_name if sector else None,
                        asset_class="CRYPTO" if s.market == "CRYPTO" else "EQUITY",
                    )
                )
            for category in CompanyLeaderboardCategory:
                snapshots.append(
                    await svc.generate_company_leaderboard(category=category, candidates=companies, **common)
                )
            market = aggregates[score.timeframe]["market"]
            if market.sector_results:
                sectors = [
                    SectorRankingCandidate(sector=s, market_net_bias=market.market_net_directional_bias)
                    for s in market.sector_results
                ]
                for category in SectorLeaderboardCategory:
                    snapshots.append(
                        await svc.generate_sector_leaderboard(category=category, candidates=sectors, **common)
                    )
        if held is not None:
            for snapshot in snapshots:
                held.add_leaderboard(snapshot)
        await _save(bag, snapshots)
        return {"snapshots": snapshots}

    async def signal(self, ctx: PipelineExecutionContext, bag: dict[str, Any]) -> dict[str, Any]:
        cutoff = bag[PipelineStageName.ORDER_FLOW_ANALYTICS.value]["cutoff"]
        confirmation = bag[PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION.value]["confirmation"]
        aggregates = bag[PipelineStageName.SECTOR_MARKET_AGGREGATION.value]["by_timeframe"]
        snapshots = bag[PipelineStageName.LEADERBOARD_RANKING.value]["snapshots"]
        svc, persist = _bind(self.e.signals, bag)
        triggered: list[Any] = []
        invalidated: list[Any] = []
        for score in bag[PipelineStageName.FLOW_STRENGTH_SCORING.value]["scores"]:
            agg = aggregates[score.timeframe]
            sector_rec = self.e.aggregation.engine.classification_registry.resolve_as_of(
                provider_instrument_key=score.provider_instrument_key, market=score.market, as_of=cutoff
            )
            sector = next(
                (
                    s
                    for s in agg["market"].sector_results
                    if sector_rec is not None and s.sector_id == sector_rec.sector_id
                ),
                None,
            )
            board = (
                CompanyLeaderboardCategory.TOP_BUYING
                if score.net_directional_bias >= 0
                else CompanyLeaderboardCategory.TOP_SELLING
            )
            entry = next(
                (
                    e
                    for snap in snapshots
                    if snap.category == board.value and snap.timeframe == score.timeframe
                    for e in snap.entries
                    if e.entity_id == score.provider_instrument_key
                ),
                None,
            )
            t, i = await svc.evaluate_signals(
                eval_input=SignalEvaluationInput(
                    company_score=score,
                    company_confirmation=confirmation,
                    company_leaderboard_entry=entry,
                    sector_aggregation=sector,
                    previous_sector_bias=agg["sector_bias_before"].get(sector.sector_id) if sector else None,
                    market_aggregation=agg["market"],
                    previous_market_bias=agg["market_bias_before"],
                    evaluation_cutoff=cutoff,
                ),
                requested_scope=ctx.access_scope,
                persist=persist,
                publish_event=False,
            )
            triggered.extend(t)
            invalidated.extend(i)
        expired = await svc.expire_signals(now_ts=cutoff)
        await _save(bag, triggered + invalidated + expired)
        return {"triggered": triggered, "invalidated": invalidated, "expired": expired}


def build_engine_stage_registry(engines: PipelineEngines) -> StageRegistry:
    """Register the real handler for each of the 10 stages."""
    stages = _EngineStages(engines)
    reg = StageRegistry()
    for name, handler in {
        PipelineStageName.INGESTION_EVENT: stages.ingestion,
        PipelineStageName.DATA_QUALITY: stages.data_quality,
        PipelineStageName.TRADE_CLASSIFICATION: stages.classification,
        PipelineStageName.ORDER_FLOW_ANALYTICS: stages.order_flow,
        PipelineStageName.INSTITUTIONAL_DETECTION: stages.detection,
        PipelineStageName.FLOW_STRENGTH_SCORING: stages.scoring,
        PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION: stages.confirm,
        PipelineStageName.SECTOR_MARKET_AGGREGATION: stages.aggregate,
        PipelineStageName.LEADERBOARD_RANKING: stages.rank,
        PipelineStageName.SIGNAL_GENERATION: stages.signal,
    }.items():
        reg.register(name, handler)
    return reg
