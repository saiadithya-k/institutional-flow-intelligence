"""Personal-scope ingestion and isolated Redis publishing for Upstox research data."""

from datetime import date, datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.market_data.domain.enums import DiscoveryRunStatus, Market
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.personal.models import (
    PersonalDepthSnapshot,
    PersonalIngestionRun,
    PersonalMarketCandle,
    PersonalMarketQuote,
)
from app.market_data.providers.upstox.constants import (
    UPSTOX_POLICY_URL,
    UPSTOX_PROVIDER_CODE,
    UPSTOX_SUPPORTED_EXCHANGES,
)
from app.market_data.providers.upstox.provider import UpstoxProvider
from app.market_data.providers.upstox.schemas import UpstoxCandle, UpstoxFeedTick
from app.market_data.quality.enums import ValidationOutcome
from app.market_data.quality.models import (
    PersonalMarketDataQuality,
    PersonalMarketDataRejection,
)
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.market_data.quality.schemas import (
    NormalizedCandleObservation,
    NormalizedDepthLevel,
    NormalizedQuoteObservation,
    QualityValidationResult,
)

logger = logging.getLogger(__name__)


class UpstoxPersonalEventPublisher:
    """Publishes personal-only Upstox events exclusively to isolated ifi:personal:upstox.* streams."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.redis = redis_client
        self.policy_service = policy_service
        self.published_count = 0
        self.failed_count = 0

    async def publish(
        self,
        *,
        event_type: EventType,
        correlation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> str | None:
        if not event_type.value.startswith("personal.upstox."):
            raise ValueError(
                f"Refusing to publish UPSTOX data to non-personal stream '{event_type.value}'."
            )
        enforce_shared_pipeline_access(
            self.policy_service,
            UPSTOX_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION],
            target_scope=DataAccessScope.PERSONAL,
            target_is_shared_pipeline=False,
        )
        if self.redis is None:
            self.failed_count += 1
            return None

        event = AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            correlation_id=correlation_id,
            source_agent_id=UPSTOX_PROVIDER_CODE,
            idempotency_key=idempotency_key,
            payload={
                **payload,
                "provider_code": UPSTOX_PROVIDER_CODE,
                "data_classification": DataClassification.PERSONAL_RESTRICTED.value,
                "access_scope": DataAccessScope.PERSONAL.value,
            },
        )
        if not event.stream_name.startswith("ifi:personal:upstox."):
            raise ValueError(f"Unsafe non-personal Redis stream target '{event.stream_name}'.")
        entry_id = await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self.published_count += 1
        return str(entry_id)


class UpstoxPersonalIngestionService:
    """Coordinates isolated PERSONAL_RESTRICTED ingestion for Upstox candles and V3 feed ticks."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: UpstoxProvider,
        settings: Settings,
        policy_service: DataAccessPolicyService | None = None,
        event_publisher: UpstoxPersonalEventPublisher | None = None,
        quality_engine: MarketDataQualityEngine | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.policy_service = policy_service
        self.event_publisher = event_publisher
        self.quality_engine = quality_engine or MarketDataQualityEngine()

    async def _resolve_indian_instrument(self, instrument_key: str) -> Instrument:
        stmt = (
            select(Instrument)
            .join(Instrument.exchange)
            .where(
                Exchange.exchange_code.in_(list(UPSTOX_SUPPORTED_EXCHANGES)),
                Instrument.market == Market.INDIA.value,
                Instrument.exchange_instrument_id == instrument_key,
            )
        )
        inst = (await self.session.execute(stmt)).scalar_one_or_none()
        if inst is None:
            raise ValueError(
                f"Instrument key '{instrument_key}' not found in Instrument Master for NSE/BSE."
            )
        return inst

    async def sync_historical_candles_v3(
        self,
        *,
        instrument_key: str,
        unit: str,
        interval: int,
        to_date: date,
        from_date: date | None = None,
        intraday: bool = False,
    ) -> PersonalIngestionRun:
        """Fetch, validate, and idempotently persist Upstox V3 candles into personal_market_candles."""
        enforce_shared_pipeline_access(
            self.policy_service,
            UPSTOX_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.PERSONAL,
            target_is_shared_pipeline=False,
        )
        run = PersonalIngestionRun(
            provider_code=UPSTOX_PROVIDER_CODE,
            run_type="INTRADAY_V3" if intraday else "HISTORICAL_V3",
            status=DiscoveryRunStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc),
        )
        self.session.add(run)
        await self.session.flush()

        try:
            inst = await self._resolve_indian_instrument(instrument_key)
            candles: list[UpstoxCandle] = (
                await self.provider.client.get_intraday_candles_v3(
                    instrument_key=instrument_key, unit=unit, interval=interval
                )
                if intraday
                else await self.provider.client.get_historical_candles_v3(
                    instrument_key=instrument_key,
                    unit=unit,
                    interval=interval,
                    to_date=to_date,
                    from_date=from_date,
                )
            )
            run.records_fetched = len(candles)
            accepted_candles: list[UpstoxCandle] = []
            for c in candles:
                seg = "NSE_INDEX" if c.instrument_key.startswith("NSE_INDEX") else "NSE_EQ"
                q_res = self.quality_engine.validate_candle(
                    NormalizedCandleObservation(
                        provider_code=UPSTOX_PROVIDER_CODE,
                        instrument_id=inst.id,
                        provider_instrument_key=c.instrument_key,
                        segment=seg,
                        timeframe=c.interval,
                        open_time_utc=c.open_time_utc,
                        exchange_local_timestamp=c.exchange_timestamp_ist,
                        open=c.open,
                        high=c.high,
                        low=c.low,
                        close=c.close,
                        volume=c.volume,
                        open_interest=c.open_interest,
                        received_timestamp=c.received_timestamp,
                        entitlement_reference=UPSTOX_POLICY_URL,
                    )
                )
                if q_res.outcome in (ValidationOutcome.ACCEPTED, ValidationOutcome.ACCEPTED_WITH_WARNINGS):
                    accepted_candles.append(c)
                    self.session.add(
                        PersonalMarketDataQuality(
                            observation_id=q_res.observation_id,
                            provider_code=q_res.provider_code,
                            instrument_id=inst.id,
                            provider_instrument_key=c.instrument_key,
                            outcome=q_res.outcome.value,
                            quality_score=q_res.quality_score,
                            quality_band=q_res.quality_band.value,
                            dimension_scores=q_res.dimension_scores.model_dump(),
                            reason_codes=[rc.value for rc in q_res.reason_codes],
                            session_state=q_res.session_state.value,
                            entitlement_reference=UPSTOX_POLICY_URL,
                        )
                    )
                else:
                    self.session.add(
                        PersonalMarketDataRejection(
                            observation_id=q_res.observation_id,
                            provider_code=q_res.provider_code,
                            instrument_id=inst.id,
                            provider_instrument_key=c.instrument_key,
                            outcome=q_res.outcome.value,
                            quality_score=q_res.quality_score,
                            reason_codes=[rc.value for rc in q_res.reason_codes],
                            warnings=q_res.warnings,
                            entitlement_reference=UPSTOX_POLICY_URL,
                        )
                    )
            if accepted_candles:
                rows = [
                    {
                        "id": uuid4(),
                        "instrument_id": inst.id,
                        "provider_code": UPSTOX_PROVIDER_CODE,
                        "provider_instrument_key": c.instrument_key,
                        "timeframe": c.interval,
                        "open_time_utc": c.open_time_utc,
                        "exchange_timestamp_ist": c.exchange_timestamp_ist,
                        "open": c.open,
                        "high": c.high,
                        "low": c.low,
                        "close": c.close,
                        "volume": c.volume,
                        "open_interest": c.open_interest,
                        "feed_mode": "intraday_v3" if intraday else "historical_v3",
                        "data_classification": DataClassification.PERSONAL_RESTRICTED.value,
                        "entitlement_reference": UPSTOX_POLICY_URL,
                        "received_timestamp": c.received_timestamp,
                    }
                    for c in accepted_candles
                ]
                stmt = (
                    pg_insert(PersonalMarketCandle)
                    .values(rows)
                    .on_conflict_do_nothing(constraint="uq_personal_candles_identity")
                )
                res = await self.session.execute(stmt)
                run.records_inserted = int(res.rowcount or 0)
            run.status = DiscoveryRunStatus.COMPLETED.value
            run.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            if self.event_publisher is not None:
                await self.event_publisher.publish(
                    event_type=EventType.PERSONAL_UPSTOX_CANDLE_INGESTED,
                    correlation_id=str(run.id),
                    payload={
                        "instrument_key": instrument_key,
                        "records_fetched": run.records_fetched,
                        "records_inserted": run.records_inserted,
                    },
                )
            return run
        except Exception as exc:
            run.status = DiscoveryRunStatus.FAILED.value
            run.error_summary = str(exc)
            run.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            raise

    async def persist_feed_tick(self, tick: UpstoxFeedTick) -> QualityValidationResult:
        """Validate entitlement + data quality, then persist accepted ticks or compact rejections."""
        enforce_shared_pipeline_access(
            self.policy_service,
            UPSTOX_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.PERSONAL,
            target_is_shared_pipeline=False,
        )
        inst = await self._resolve_indian_instrument(tick.instrument_key)
        seg = "NSE_INDEX" if tick.instrument_key.startswith("NSE_INDEX") else "NSE_EQ"
        q_res = self.quality_engine.validate_quote(
            NormalizedQuoteObservation(
                provider_code=UPSTOX_PROVIDER_CODE,
                instrument_id=inst.id,
                provider_instrument_key=tick.instrument_key,
                segment=seg,
                feed_mode=tick.feed_mode,
                ltp=tick.ltp,
                ltq=tick.ltq,
                volume_traded_today=tick.volume_traded_today,
                depth=[
                    NormalizedDepthLevel(
                        bid_price=d.bid_price,
                        bid_quantity=d.bid_quantity,
                        ask_price=d.ask_price,
                        ask_quantity=d.ask_quantity,
                    )
                    for d in tick.depth
                ],
                source_timestamp_utc=tick.source_timestamp_utc,
                exchange_local_timestamp=tick.exchange_timestamp_ist,
                received_timestamp=tick.received_timestamp,
                entitlement_reference=UPSTOX_POLICY_URL,
            )
        )
        if q_res.outcome not in (ValidationOutcome.ACCEPTED, ValidationOutcome.ACCEPTED_WITH_WARNINGS):
            self.session.add(
                PersonalMarketDataRejection(
                    observation_id=q_res.observation_id,
                    provider_code=q_res.provider_code,
                    instrument_id=inst.id,
                    provider_instrument_key=tick.instrument_key,
                    outcome=q_res.outcome.value,
                    quality_score=q_res.quality_score,
                    reason_codes=[rc.value for rc in q_res.reason_codes],
                    warnings=q_res.warnings,
                    entitlement_reference=UPSTOX_POLICY_URL,
                )
            )
            await self.session.commit()
            return q_res

        self.session.add(
            PersonalMarketDataQuality(
                observation_id=q_res.observation_id,
                provider_code=q_res.provider_code,
                instrument_id=inst.id,
                provider_instrument_key=tick.instrument_key,
                outcome=q_res.outcome.value,
                quality_score=q_res.quality_score,
                quality_band=q_res.quality_band.value,
                dimension_scores=q_res.dimension_scores.model_dump(),
                reason_codes=[rc.value for rc in q_res.reason_codes],
                session_state=q_res.session_state.value,
                entitlement_reference=UPSTOX_POLICY_URL,
            )
        )
        self.session.add(
            PersonalMarketQuote(
                instrument_id=inst.id,
                provider_code=UPSTOX_PROVIDER_CODE,
                provider_instrument_key=tick.instrument_key,
                feed_mode=tick.feed_mode,
                ltp=tick.ltp,
                close_price=tick.close_price,
                atp=tick.atp,
                volume_traded_today=tick.volume_traded_today,
                open_interest=tick.open_interest,
                implied_volatility=tick.implied_volatility,
                option_greeks=tick.option_greeks.model_dump(mode="json") if tick.option_greeks else None,
                source_timestamp_utc=tick.source_timestamp_utc,
                exchange_timestamp_ist=tick.exchange_timestamp_ist,
                received_timestamp=tick.received_timestamp,
                data_classification=DataClassification.PERSONAL_RESTRICTED.value,
                entitlement_reference=UPSTOX_POLICY_URL,
            )
        )
        if tick.depth:
            self.session.add(
                PersonalDepthSnapshot(
                    instrument_id=inst.id,
                    provider_code=UPSTOX_PROVIDER_CODE,
                    provider_instrument_key=tick.instrument_key,
                    feed_mode=tick.feed_mode,
                    depth_levels=[d.model_dump(mode="json") for d in tick.depth],
                    total_buy_quantity=tick.total_buy_quantity,
                    total_sell_quantity=tick.total_sell_quantity,
                    source_timestamp_utc=tick.source_timestamp_utc,
                    exchange_timestamp_ist=tick.exchange_timestamp_ist,
                    received_timestamp=tick.received_timestamp,
                    data_classification=DataClassification.PERSONAL_RESTRICTED.value,
                    entitlement_reference=UPSTOX_POLICY_URL,
                )
            )
        await self.session.commit()
        return q_res
        return q_res
