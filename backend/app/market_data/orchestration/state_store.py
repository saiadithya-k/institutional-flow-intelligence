"""Saves the latest pipeline results and restores them into the in-memory engines at startup.

The API reads from the engines, and the per-stage tables do not hold every field of the engine
models. This store keeps the latest full model per key, and rebuilds open windows from saved trades.
Only shared data is stored here: the pipeline does not run personal trade flow.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.entitlements.enums import DataClassification
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.aggregation.schemas import (
    MarketAggregationResult,
    SectorAggregationResult,
    SectorClassificationRecord,
)
from app.market_data.confirmation.schemas import MultiTimeframeConfirmationResult
from app.market_data.confirmation.timeframe_groups import SUPPORTED_TIMEFRAMES
from app.market_data.flow.aggregation import MAX_WINDOWS_PER_SERIES
from app.market_data.flow.enums import AggregateStatus, AggressorSide
from app.market_data.flow.models import MarketFlowAggregate, TradeFlowObservation
from app.market_data.flow.schemas import MarketFlowAggregateSchema, TradeFlowClassificationResult
from app.market_data.flow.windows import TIMEFRAME_SECONDS, compute_window_bounds
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.institutional.schemas import InstitutionalActivityCandidateSchema
from app.market_data.leaderboards.schemas import LeaderboardSnapshot
from app.market_data.orchestration.models import PipelineStateHistory, PipelineStateSnapshot
from app.market_data.signals.schemas import FlowSignalRecord

if TYPE_CHECKING:
    from app.market_data.orchestration.engine_stages import PipelineEngines

logger = logging.getLogger(__name__)

# Written into each saved trade's provenance so the trade can be replayed into the right window.
PIPELINE_PROVENANCE_KEY = "pipeline"

TRADE_RESTORE_DAYS = 2
# Newest trades replayed after a restart, shared by all instruments. Database totals cover the rest.
MAX_REPLAYED_TRADES = 30_000
MIN_REPLAYED_PER_INSTRUMENT = 500
WINDOW_RESTORE_DAYS = 60
STATE_RESTORE_DAYS = 30

_KINDS: dict[type[BaseModel], str] = {
    FlowStrengthScoreResult: "score",
    MultiTimeframeConfirmationResult: "confirmation",
    InstitutionalActivityCandidateSchema: "candidate",
    SectorAggregationResult: "sector",
    MarketAggregationResult: "market",
    LeaderboardSnapshot: "leaderboard",
    FlowSignalRecord: "signal",
}

# Kinds with a history view, and how many results the engines keep per key.
HISTORY_LIMITS = {"score": 200, "confirmation": 200, "market": 200, "leaderboard": 50}


def _as_of(item: Any) -> datetime:
    return item.window_end if isinstance(item, FlowStrengthScoreResult) else item.evaluation_cutoff


def _state_key(item: BaseModel) -> str:
    if isinstance(item, FlowStrengthScoreResult):
        return f"{item.provider_code}|{item.provider_instrument_key}|{item.timeframe}"
    if isinstance(item, MultiTimeframeConfirmationResult):
        return f"{item.provider_code}|{item.provider_instrument_key}"
    if isinstance(item, InstitutionalActivityCandidateSchema):
        return item.candidate_key
    if isinstance(item, SectorAggregationResult):
        return f"{item.provider_code}|{item.market}|{item.sector_id}|{item.timeframe}"
    if isinstance(item, MarketAggregationResult):
        return f"{item.provider_code}|{item.market}|{item.timeframe}"
    if isinstance(item, LeaderboardSnapshot):
        return item.leaderboard_id
    if isinstance(item, FlowSignalRecord):
        return str(item.signal_id)
    raise TypeError(f"Unsupported pipeline state type {type(item).__name__}")


def _refuse_personal(item: BaseModel) -> None:
    if getattr(item, "data_classification", None) == DataClassification.PERSONAL_RESTRICTED:
        raise ValueError("Refusing to save personal data in shared pipeline state.")


@dataclass
class HeldResults:
    """Results already in the engines but not in the database yet.

    Instruments that close a window at the same time each update the same leaderboards and market
    totals. Only the last version is kept here, so it is written once instead of once per instrument.
    """

    trades: list[dict[str, Any]] = field(default_factory=list)
    leaderboards: dict[tuple[str, datetime], LeaderboardSnapshot] = field(default_factory=dict)
    state: dict[tuple[str, str, datetime | None], BaseModel] = field(default_factory=dict)

    def add_state(self, items: Iterable[BaseModel]) -> None:
        for item in items:
            _refuse_personal(item)
            kind = _KINDS[type(item)]
            key = (kind, _state_key(item), _as_of(item) if kind in HISTORY_LIMITS else None)
            self.state.pop(key, None)  # Keep the newest result last.
            self.state[key] = item

    def add_leaderboard(self, snapshot: LeaderboardSnapshot) -> None:
        _refuse_personal(snapshot)
        self.leaderboards[(snapshot.leaderboard_id, snapshot.evaluation_cutoff)] = snapshot


async def save_state(session: AsyncSession, items: Iterable[BaseModel]) -> None:
    """Upsert the latest state for each item and commit. Refuses personal data."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    history: dict[tuple[str, str, datetime], dict[str, Any]] = {}
    for item in items:
        _refuse_personal(item)
        kind, key = _KINDS[type(item)], _state_key(item)
        rows[(kind, key)] = {
            "kind": kind,
            "state_key": key,
            "payload": item.model_dump(mode="json"),
        }
        if kind in HISTORY_LIMITS:
            as_of = _as_of(item)
            history[(kind, key, as_of)] = {**rows[(kind, key)], "as_of": as_of}
    if not rows:
        return
    for chunk in _chunks(list(rows.values())):
        stmt = pg_insert(PipelineStateSnapshot).values(chunk)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["kind", "state_key"],
                set_={"payload": stmt.excluded.payload, "updated_at": func.now()},
            )
        )
    for chunk in _chunks(list(history.values())):
        # Several instruments update the same market result or leaderboard; keep the last one.
        stmt = pg_insert(PipelineStateHistory).values(chunk)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["kind", "state_key", "as_of"], set_={"payload": stmt.excluded.payload}
            )
        )
    await session.commit()


def _chunks(rows: list[dict[str, Any]], size: int = 500) -> Iterable[list[dict[str, Any]]]:
    return (rows[i : i + size] for i in range(0, len(rows), size))


async def prune_history(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Delete history the engines would not load again. Returns the number of deleted rows."""
    deleted = 0
    async with session_factory() as session:
        for kind, limit in HISTORY_LIMITS.items():
            result = await session.execute(
                text(
                    "DELETE FROM pipeline_state_history h USING ("
                    " SELECT state_key, as_of, row_number() OVER"
                    " (PARTITION BY state_key ORDER BY as_of DESC) AS n"
                    " FROM pipeline_state_history WHERE kind = :kind) old"
                    " WHERE h.kind = :kind AND h.state_key = old.state_key AND h.as_of = old.as_of"
                    " AND old.n > :limit"
                ),
                {"kind": kind, "limit": limit},
            )
            deleted += result.rowcount
        await session.commit()
    return deleted


async def prune_trades(session_factory: async_sessionmaker[AsyncSession], keep_days: int) -> int:
    """Delete single trades older than `keep_days`. The results calculated from them stay."""
    deleted = 0
    async with session_factory() as session:
        while True:
            result = await session.execute(
                text(
                    "DELETE FROM trade_flow_observations WHERE id IN (SELECT id FROM trade_flow_observations"
                    " WHERE source_timestamp < now() - make_interval(days => :days) LIMIT 20000)"
                ),
                {"days": keep_days},
            )
            await session.commit()  # Small steps, so new trades can be saved in between.
            deleted += result.rowcount
            if result.rowcount == 0:
                return deleted


def _trade_from_row(row: TradeFlowObservation) -> TradeFlowClassificationResult:
    return TradeFlowClassificationResult(
        observation_id=row.id,
        **{
            name: getattr(row, name)
            for name in TradeFlowClassificationResult.model_fields
            if name not in ("observation_id", "evidence_notes")
        },
    )


def _aggregate_from_row(row: MarketFlowAggregate) -> MarketFlowAggregateSchema:
    # Open/high/low/close are not stored in the table, so they stay empty for these older windows.
    columns = {c.name for c in MarketFlowAggregate.__table__.columns}
    values = {n: getattr(row, n) for n in MarketFlowAggregateSchema.model_fields if n in columns}
    total = row.total_quantity
    values["classification_coverage"] = (
        round(float(row.classified_quantity / total), 4) if total > Decimal("0") else 0.0
    )
    return MarketFlowAggregateSchema(**values)


async def restore_engines(
    session_factory: async_sessionmaker[AsyncSession],
    engines: "PipelineEngines",
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Load saved trades, windows and results into empty engines. Returns counts per kind."""
    current = now or datetime.now(timezone.utc)
    counts: dict[str, int] = {}
    async with session_factory() as session:
        counts["sector_classification"] = await _restore_sectors(session, engines)
        counts["trade"] = await _restore_trades(session, engines, current)
        counts["analyzed_window"] = await _mark_analyzed_windows(session, engines)
        counts["saved_window"] = await _restore_saved_windows(session, engines, current)
        restorers = {
            "score": engines.flow_strength.engine.restore,
            "confirmation": engines.confirmation.engine.restore,
            "candidate": engines.institutional.engine.restore,
            "sector": engines.aggregation.engine.restore_sector,
            "market": engines.aggregation.engine.restore_market,
            "leaderboard": engines.leaderboard.engine.restore,
            "signal": engines.signals.engine.restore,
        }
        for model, kind in _KINDS.items():
            latest = (
                await session.execute(
                    select(PipelineStateSnapshot.state_key, PipelineStateSnapshot.payload)
                    .where(
                        PipelineStateSnapshot.kind == kind,
                        PipelineStateSnapshot.updated_at >= current - timedelta(days=STATE_RESTORE_DAYS),
                    )
                    .order_by(PipelineStateSnapshot.updated_at)
                )
            ).all()
            items = {key: model.model_validate(payload) for key, payload in latest}
            if kind in HISTORY_LIMITS:
                counts[f"{kind}_history"] = await _restore_history(
                    session, kind, model, items, restorers[kind]
                )
            # Restored last, so it is the current result as well as the newest history entry.
            for item in items.values():
                restorers[kind](item)
            counts[kind] = len(items)
    return counts


async def _restore_history(
    session: AsyncSession,
    kind: str,
    model: type[BaseModel],
    latest: dict[str, Any],
    restore: Callable[[Any], None],
) -> int:
    """Load results older than the latest one of each key, oldest first."""
    h = PipelineStateHistory
    ranked = (
        select(
            h.state_key,
            h.as_of,
            h.payload,
            func.row_number().over(partition_by=h.state_key, order_by=h.as_of.desc()).label("n"),
        )
        .where(h.kind == kind)
        .subquery()
    )
    rows = await session.execute(
        select(ranked.c.state_key, ranked.c.as_of, ranked.c.payload)
        .where(ranked.c.n <= HISTORY_LIMITS[kind])
        .order_by(ranked.c.as_of)
    )
    loaded = 0
    for key, as_of, payload in rows:
        if key in latest and as_of < _as_of(latest[key]):
            restore(model.model_validate(payload))
            loaded += 1
    return loaded


async def _mark_analyzed_windows(session: AsyncSession, engines: "PipelineEngines") -> int:
    """Find restored open windows that were analyzed before the restart, so they are not repeated."""
    if not engines.open_windows:
        return 0
    a = MarketFlowAggregate
    rows = await session.execute(
        select(a.provider_code, a.provider_instrument_key, a.timeframe, a.window_start).where(
            a.status == AggregateStatus.FINAL.value,
            a.window_start >= min(w.window_start for w in engines.open_windows.values()),
        )
    )
    marked = 0
    for provider, instrument, timeframe, window_start in rows:
        window = engines.open_windows.get((provider, instrument, timeframe))
        if window is not None and window.window_start == window_start:
            engines.mark_analyzed((provider, instrument, timeframe), window_start)
            marked += 1
    return marked


async def _restore_sectors(session: AsyncSession, engines: "PipelineEngines") -> int:
    registry = engines.aggregation.engine.classification_registry
    rows = (
        await session.scalars(
            select(MarketSectorClassification)
            .where(MarketSectorClassification.is_active.is_(True))
            .order_by(MarketSectorClassification.effective_from)
        )
    ).all()
    loaded = 0
    for r in rows:
        try:
            registry.register(
                SectorClassificationRecord(
                    classification_id=r.id,
                    provider_instrument_key=r.provider_instrument_key,
                    instrument_id=r.instrument_id,
                    market=r.market,
                    sector_id=r.sector_id,
                    sector_name=r.sector_name,
                    classification_source=r.classification_source,
                    effective_from=r.effective_from,
                    effective_to=r.effective_to,
                )
            )
            loaded += 1
        except ValueError as exc:
            logger.warning("Skipped a sector classification: %s", exc)
    return loaded


async def _restore_trades(session: AsyncSession, engines: "PipelineEngines", now: datetime) -> int:
    """Replay the newest saved trades, on top of database totals for the trades before them.

    Replaying every trade would take minutes on a busy day. The replay does not re-run later stages.
    """
    t = TradeFlowObservation
    since = (now - timedelta(days=TRADE_RESTORE_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
    # Trades without this were not written by this pipeline, so their market is unknown.
    from_pipeline = func.json_extract_path(t.provenance_metadata, PIPELINE_PROVENANCE_KEY).is_not(None)
    instruments = (
        await session.execute(
            select(t.provider_code, t.provider_instrument_key).where(t.source_timestamp >= since).distinct()
        )
    ).all()
    if not instruments:
        return 0
    limit = max(MIN_REPLAYED_PER_INSTRUMENT, MAX_REPLAYED_TRADES // len(instruments))
    replay: list[TradeFlowObservation] = []
    for provider, key in instruments:
        mine = (t.provider_code == provider, t.provider_instrument_key == key, from_pipeline)
        cutoff = await session.scalar(
            select(t.source_timestamp)
            .where(*mine, t.source_timestamp >= since)
            .order_by(t.source_timestamp.desc())
            .offset(limit - 1)
            .limit(1)
        )
        rows = (await session.scalars(select(t).where(*mine, t.source_timestamp >= (cutoff or since)))).all()
        if cutoff is not None:
            await _restore_totals(session, engines, rows[0], mine, since, cutoff)
        replay.extend(rows)
    for row in sorted(replay, key=lambda r: (r.source_timestamp, r.created_at)):
        meta = row.provenance_metadata[PIPELINE_PROVENANCE_KEY]
        engines.restore_trade(
            _trade_from_row(row),
            market=meta["market"],
            quality_score=float(meta["quality_score"]),
            session_valid=bool(meta["session_valid"]),
            currency=meta.get("currency") or ("USDT" if meta["market"] == "CRYPTO" else "USD"),
        )
    return len(replay)


async def _restore_totals(
    session: AsyncSession,
    engines: "PipelineEngines",
    sample: TradeFlowObservation,
    mine: tuple[ColumnElement[bool], ...],
    since: datetime,
    cutoff: datetime,
) -> None:
    """Load the windows of one instrument from the start of the trading day until `cutoff`."""
    t = TradeFlowObservation
    market = sample.provenance_metadata[PIPELINE_PROVENANCE_KEY]["market"]
    day_start, _ = compute_window_bounds(cutoff, "1d", market=market)
    minute = func.date_trunc("minute", t.source_timestamp)
    sides = {
        "buy": t.aggressor_side == AggressorSide.BUY_INITIATED.value,
        "sell": t.aggressor_side == AggressorSide.SELL_INITIATED.value,
        "unknown": t.aggressor_side.not_in(
            (AggressorSide.BUY_INITIATED.value, AggressorSide.SELL_INITIATED.value)
        ),
    }
    sums = [
        column
        for side, is_side in sides.items()
        for column in (
            func.count().filter(is_side).label(f"{side}_trade_count"),
            func.coalesce(func.sum(t.trade_quantity).filter(is_side), 0).label(f"{side}_quantity"),
            func.coalesce(func.sum(t.trade_value).filter(is_side), 0).label(f"{side}_trade_value"),
        )
    ]
    # first() and last() are TimescaleDB functions: the price at the earliest and latest time.
    minutes = await session.execute(
        select(
            minute.label("minute"),
            *sums,
            func.first(t.trade_price, t.source_timestamp).label("open_price"),
            func.max(t.trade_price).label("high_price"),
            func.min(t.trade_price).label("low_price"),
            func.last(t.trade_price, t.source_timestamp).label("close_price"),
            func.max(t.source_timestamp).label("source_watermark"),
        )
        .where(*mine, t.source_timestamp >= max(day_start, since), t.source_timestamp < cutoff)
        .group_by(minute)
        .order_by(minute)
    )
    windows: dict[tuple[str, datetime], MarketFlowAggregateSchema] = {}
    cvd_volume = cvd_value = Decimal("0")
    trade_count = 0
    watermark: datetime | None = None
    for row in minutes.mappings():
        cvd_volume += row["buy_quantity"] - row["sell_quantity"]
        cvd_value += row["buy_trade_value"] - row["sell_trade_value"]
        trade_count += sum(row[f"{side}_trade_count"] for side in sides)
        watermark = row["source_watermark"]
        for timeframe in SUPPORTED_TIMEFRAMES:
            start, end = compute_window_bounds(row["minute"], timeframe, market=market)
            window = windows.get((timeframe, start))
            if window is None:
                is_open = start == compute_window_bounds(cutoff, timeframe, market=market)[0]
                window = windows[(timeframe, start)] = MarketFlowAggregateSchema(
                    provider_code=sample.provider_code,
                    provider_instrument_key=sample.provider_instrument_key,
                    instrument_id=sample.instrument_id,
                    market=market,
                    timeframe=timeframe,
                    window_start=start,
                    window_end=end,
                    status=AggregateStatus.OPEN if is_open else AggregateStatus.FINAL,
                    open_price=row["open_price"],
                    high_price=row["high_price"],
                    low_price=row["low_price"],
                    data_classification=sample.data_classification,
                    entitlement_reference=sample.entitlement_reference,
                )
            for column in sums:
                setattr(window, column.name, getattr(window, column.name) + row[column.name])
            window.high_price = max(window.high_price, row["high_price"])
            window.low_price = min(window.low_price, row["low_price"])
            window.close_price = row["close_price"]
            window.source_watermark = watermark
            window.cvd_volume, window.cvd_value = cvd_volume, cvd_value
    aggregator = engines.order_flow.aggregator
    for window in windows.values():
        aggregator.restore_totals(window)
    if watermark is None:
        return
    for timeframe in SUPPORTED_TIMEFRAMES:
        aggregator.cvd_tracker.restore(
            provider_code=sample.provider_code,
            instrument_key=sample.provider_instrument_key,
            market=market,
            timeframe=timeframe,
            cvd_volume=cvd_volume,
            cvd_value=cvd_value,
            trade_count=trade_count,
            as_of=watermark,
        )


async def _restore_saved_windows(
    session: AsyncSession, engines: "PipelineEngines", now: datetime
) -> int:
    """Load older finished windows, as far back as the window history kept in memory."""
    rows = (
        await session.scalars(
            select(MarketFlowAggregate)
            .where(
                MarketFlowAggregate.status == AggregateStatus.FINAL.value,
                or_(
                    *(
                        and_(
                            MarketFlowAggregate.timeframe == tf,
                            MarketFlowAggregate.window_start
                            >= now
                            - min(
                                timedelta(days=WINDOW_RESTORE_DAYS),
                                timedelta(seconds=TIMEFRAME_SECONDS[tf] * MAX_WINDOWS_PER_SERIES),
                            ),
                        )
                        for tf in SUPPORTED_TIMEFRAMES
                    )
                ),
            )
            .order_by(MarketFlowAggregate.window_start)
        )
    ).all()
    return sum(
        engines.order_flow.aggregator.restore_window(_aggregate_from_row(r)) for r in rows
    )
