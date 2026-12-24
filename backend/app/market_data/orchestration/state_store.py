"""Saves the latest pipeline results and restores them into the in-memory engines at startup.

The API reads from the engines, and the per-stage tables do not hold every field of the engine
models. This store keeps the latest full model per key, and rebuilds open windows from saved trades.
Only shared data is stored here: the pipeline does not run personal trade flow.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlalchemy import func, select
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
from app.market_data.flow.enums import AggregateStatus
from app.market_data.flow.models import MarketFlowAggregate, TradeFlowObservation
from app.market_data.flow.schemas import MarketFlowAggregateSchema, TradeFlowClassificationResult
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult
from app.market_data.institutional.schemas import InstitutionalActivityCandidateSchema
from app.market_data.leaderboards.schemas import LeaderboardSnapshot
from app.market_data.orchestration.models import PipelineStateSnapshot
from app.market_data.signals.schemas import FlowSignalRecord

if TYPE_CHECKING:
    from app.market_data.orchestration.engine_stages import PipelineEngines

logger = logging.getLogger(__name__)

# Written into each saved trade's provenance so the trade can be replayed into the right window.
PIPELINE_PROVENANCE_KEY = "pipeline"

TRADE_RESTORE_DAYS = 2
MAX_RESTORED_TRADES = 200_000
LONG_TIMEFRAMES = ("1h", "4h", "1d")
LONG_WINDOW_RESTORE_DAYS = 60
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


async def save_state(session: AsyncSession, items: Iterable[BaseModel]) -> None:
    """Upsert the latest state for each item. Refuses personal data."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for item in items:
        if getattr(item, "data_classification", None) == DataClassification.PERSONAL_RESTRICTED:
            raise ValueError("Refusing to save personal data in shared pipeline state.")
        kind, key = _KINDS[type(item)], _state_key(item)
        rows[(kind, key)] = {
            "kind": kind,
            "state_key": key,
            "payload": item.model_dump(mode="json"),
        }
    if not rows:
        return
    stmt = pg_insert(PipelineStateSnapshot).values(list(rows.values()))
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["kind", "state_key"],
            set_={"payload": stmt.excluded.payload, "updated_at": func.now()},
        )
    )
    await session.commit()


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
        counts["long_window"] = await _restore_long_windows(session, engines, current)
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
            payloads = (
                await session.scalars(
                    select(PipelineStateSnapshot.payload)
                    .where(
                        PipelineStateSnapshot.kind == kind,
                        PipelineStateSnapshot.updated_at >= current - timedelta(days=STATE_RESTORE_DAYS),
                    )
                    .order_by(PipelineStateSnapshot.updated_at)
                )
            ).all()
            for payload in payloads:
                restorers[kind](model.model_validate(payload))
            counts[kind] = len(payloads)
    return counts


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
    """Replay recent saved trades into the window aggregator without re-running later stages."""
    since = (now - timedelta(days=TRADE_RESTORE_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (
        await session.scalars(
            select(TradeFlowObservation)
            .where(TradeFlowObservation.source_timestamp >= since)
            .order_by(TradeFlowObservation.source_timestamp.desc(), TradeFlowObservation.created_at.desc())
            .limit(MAX_RESTORED_TRADES)
        )
    ).all()
    if len(rows) == MAX_RESTORED_TRADES:
        logger.warning(
            "Only the latest %d trades were restored; the oldest restored windows may be partial.",
            MAX_RESTORED_TRADES,
        )
    restored = 0
    for row in reversed(rows):
        meta = (row.provenance_metadata or {}).get(PIPELINE_PROVENANCE_KEY)
        if not meta:
            continue  # Not written by this pipeline, so its market is unknown.
        engines.restore_trade(
            _trade_from_row(row),
            market=meta["market"],
            quality_score=float(meta["quality_score"]),
            session_valid=bool(meta["session_valid"]),
        )
        restored += 1
    return restored


async def _restore_long_windows(
    session: AsyncSession, engines: "PipelineEngines", now: datetime
) -> int:
    """Load older 1h/4h/1d windows, which need more history than the replayed trades cover."""
    rows = (
        await session.scalars(
            select(MarketFlowAggregate)
            .where(
                MarketFlowAggregate.timeframe.in_(LONG_TIMEFRAMES),
                MarketFlowAggregate.status == AggregateStatus.FINAL.value,
                MarketFlowAggregate.window_start >= now - timedelta(days=LONG_WINDOW_RESTORE_DAYS),
            )
            .order_by(MarketFlowAggregate.window_start)
        )
    ).all()
    return sum(
        engines.order_flow.aggregator.restore_window(_aggregate_from_row(r)) for r in rows
    )
