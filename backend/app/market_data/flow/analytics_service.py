"""Service layer for M2.3.2 Volume & Order-Flow Analytics with DB, Redis, and entitlement isolation."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.market_data.flow.aggregation import VolumeOrderFlowAggregator
from app.market_data.flow.enums import AggregateStatus, CvdResetPolicy
from app.market_data.flow.models import (
    MarketFlowAggregate,
    MarketFlowCvdState,
    PersonalMarketFlowAggregate,
)
from app.market_data.flow.schemas import (
    MarketFlowAggregateSchema,
    OrderFlowAggregationMetrics,
    TradeFlowClassificationResult,
    VolumeSurgeSchema,
)
from app.market_data.flow.volume_profile import VolumeSurgeAnalyzer


class OrderFlowAnalyticsService:
    """Orchestrates eligible trade aggregation, CVD, volume surge, persistence, and events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        aggregator: VolumeOrderFlowAggregator | None = None,
        surge_analyzer: VolumeSurgeAnalyzer | None = None,
        session: AsyncSession | None = None,
        redis_client: Redis | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.aggregator = aggregator or VolumeOrderFlowAggregator()
        self.surge_analyzer = surge_analyzer or VolumeSurgeAnalyzer()
        self.session = session
        self.redis = redis_client
        self.published_events: int = 0

    async def process_classified_trade(
        self,
        trade: TradeFlowClassificationResult,
        *,
        timeframe: str = "1m",
        market: str = "UNITED_STATES",
        reset_policy: CvdResetPolicy = CvdResetPolicy.SESSION,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> MarketFlowAggregateSchema | None:
        """Aggregate an eligible classified trade under fail-closed entitlement checks."""
        is_personal = (
            trade.data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            trade.provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        agg = self.aggregator.ingest_trade(
            trade,
            timeframe=timeframe,
            market=market,
            reset_policy=reset_policy,
        )
        if agg is None:
            return None

        if persist and self.session is not None:
            await self._upsert_aggregate(agg, is_personal=is_personal, reset_policy=reset_policy)

        if publish_event and self.redis is not None:
            await self._publish_aggregate_event(agg, is_personal=is_personal)

        return agg

    async def save_aggregate(
        self,
        agg: MarketFlowAggregateSchema,
        *,
        reset_policy: CvdResetPolicy = CvdResetPolicy.SESSION,
    ) -> None:
        """Save a shared window. Personal data is refused: the running-delta table is shared."""
        if agg.data_classification == DataClassification.PERSONAL_RESTRICTED:
            raise ValueError("Refusing to save a personal window to shared tables.")
        if self.session is not None:
            await self._upsert_aggregate(agg, is_personal=False, reset_policy=reset_policy)

    async def _upsert_aggregate(
        self,
        agg: MarketFlowAggregateSchema,
        *,
        is_personal: bool,
        reset_policy: CvdResetPolicy,
    ) -> None:
        assert self.session is not None
        model_cls: Any = (
            PersonalMarketFlowAggregate if is_personal else MarketFlowAggregate
        )
        constraint_name = "uq_p_mf_agg_identity" if is_personal else "uq_mf_agg_identity"
        row = {
            "id": uuid4(),
            "provider_code": agg.provider_code,
            "instrument_id": agg.instrument_id,
            "provider_instrument_key": agg.provider_instrument_key,
            "market": agg.market,
            "timeframe": agg.timeframe,
            "window_start": agg.window_start,
            "window_end": agg.window_end,
            "status": agg.status.value,
            "calculation_version": agg.calculation_version,
            "source_watermark": agg.source_watermark,
            "total_trade_count": agg.total_trade_count,
            "buy_trade_count": agg.buy_trade_count,
            "sell_trade_count": agg.sell_trade_count,
            "unknown_trade_count": agg.unknown_trade_count,
            "total_quantity": agg.total_quantity,
            "classified_quantity": agg.classified_quantity,
            "buy_quantity": agg.buy_quantity,
            "sell_quantity": agg.sell_quantity,
            "unknown_quantity": agg.unknown_quantity,
            "total_trade_value": agg.total_trade_value,
            "buy_trade_value": agg.buy_trade_value,
            "sell_trade_value": agg.sell_trade_value,
            "unknown_trade_value": agg.unknown_trade_value,
            "volume_delta": agg.volume_delta,
            "trade_value_delta": agg.trade_value_delta,
            "volume_imbalance": agg.volume_imbalance,
            "trade_value_imbalance": agg.trade_value_imbalance,
            "unknown_ratio": agg.unknown_ratio,
            "cvd_volume": agg.cvd_volume,
            "cvd_value": agg.cvd_value,
            "data_classification": agg.data_classification.value,
            "entitlement_reference": agg.entitlement_reference,
            "created_at": datetime.now(timezone.utc),
        }
        stmt = pg_insert(model_cls).values([row])
        stmt = stmt.on_conflict_do_update(
            constraint=constraint_name,
            set_={
                "status": stmt.excluded.status,
                "source_watermark": stmt.excluded.source_watermark,
                "total_trade_count": stmt.excluded.total_trade_count,
                "buy_trade_count": stmt.excluded.buy_trade_count,
                "sell_trade_count": stmt.excluded.sell_trade_count,
                "unknown_trade_count": stmt.excluded.unknown_trade_count,
                "total_quantity": stmt.excluded.total_quantity,
                "classified_quantity": stmt.excluded.classified_quantity,
                "buy_quantity": stmt.excluded.buy_quantity,
                "sell_quantity": stmt.excluded.sell_quantity,
                "unknown_quantity": stmt.excluded.unknown_quantity,
                "total_trade_value": stmt.excluded.total_trade_value,
                "buy_trade_value": stmt.excluded.buy_trade_value,
                "sell_trade_value": stmt.excluded.sell_trade_value,
                "unknown_trade_value": stmt.excluded.unknown_trade_value,
                "volume_delta": stmt.excluded.volume_delta,
                "trade_value_delta": stmt.excluded.trade_value_delta,
                "volume_imbalance": stmt.excluded.volume_imbalance,
                "trade_value_imbalance": stmt.excluded.trade_value_imbalance,
                "unknown_ratio": stmt.excluded.unknown_ratio,
                "cvd_volume": stmt.excluded.cvd_volume,
                "cvd_value": stmt.excluded.cvd_value,
            },
        )
        await self.session.execute(stmt)

        cvd_stmt = pg_insert(MarketFlowCvdState).values(
            [
                {
                    "id": uuid4(),
                    "provider_code": agg.provider_code,
                    "provider_instrument_key": agg.provider_instrument_key,
                    "market": agg.market,
                    "timeframe": agg.timeframe,
                    "reset_policy": reset_policy.value,
                    "cvd_volume": agg.cvd_volume,
                    "cvd_value": agg.cvd_value,
                    "calculation_version": agg.calculation_version,
                    "source_watermark": agg.source_watermark,
                }
            ]
        )
        cvd_stmt = cvd_stmt.on_conflict_do_update(
            constraint="uq_mf_cvd_identity",
            set_={
                "cvd_volume": cvd_stmt.excluded.cvd_volume,
                "cvd_value": cvd_stmt.excluded.cvd_value,
                "source_watermark": cvd_stmt.excluded.source_watermark,
            },
        )
        await self.session.execute(cvd_stmt)
        await self.session.commit()

    async def _publish_aggregate_event(
        self,
        agg: MarketFlowAggregateSchema,
        *,
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        if agg.status == AggregateStatus.REBUILDING:
            # Never publish rebuilding/incomplete aggregates as FINAL
            return
        event_type = (
            EventType.PERSONAL_MARKET_FLOW_AGGREGATE_UPDATED
            if is_personal
            else EventType.MARKET_FLOW_AGGREGATE_UPDATED
        )
        event = AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            source_agent_id=agg.provider_code,
            idempotency_key=f"agg:{agg.provider_code}:{agg.provider_instrument_key}:{agg.timeframe}:{agg.window_start.isoformat()}:{agg.total_trade_count}",
            payload={
                "event_name": "market_flow.aggregate_updated.v1",
                "instrument_key": agg.provider_instrument_key,
                "market": agg.market,
                "timeframe": agg.timeframe,
                "window_start": agg.window_start.isoformat(),
                "window_end": agg.window_end.isoformat(),
                "buy_quantity": str(agg.buy_quantity),
                "sell_quantity": str(agg.sell_quantity),
                "unknown_quantity": str(agg.unknown_quantity),
                "volume_delta": str(agg.volume_delta),
                "trade_value_delta": str(agg.trade_value_delta),
                "volume_imbalance": str(agg.volume_imbalance) if agg.volume_imbalance is not None else None,
                "cvd": str(agg.cvd_volume),
                "unknown_ratio": str(agg.unknown_ratio) if agg.unknown_ratio is not None else None,
                "aggregate_status": agg.status.value,
                "data_classification": agg.data_classification.value,
                "calculation_version": agg.calculation_version,
                "source_watermark": agg.source_watermark.isoformat() if agg.source_watermark else None,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal aggregate to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self.published_events += 1

    def compute_volume_surge(
        self,
        *,
        instrument_key: str,
        timeframe: str = "1m",
        provider_code: str | None = None,
        as_of: datetime | None = None,
    ) -> VolumeSurgeSchema | None:
        """Compute descriptive volume surge for the latest window of an instrument."""
        windows = self.aggregator.list_aggregates(
            instrument_key=instrument_key,
            provider_code=provider_code,
            timeframe=timeframe,
        )
        if not windows:
            return None
        current = windows[-1]
        return self.surge_analyzer.compute_surge(current, windows[:-1], as_of=as_of)

    def metrics(self) -> OrderFlowAggregationMetrics:
        return self.aggregator.metrics.model_copy(deep=True)
