"""Orchestration service for Trade Flow Classification with entitlement, quality, DB, and Redis isolation."""

from datetime import datetime, timezone
from decimal import Decimal
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_shared_pipeline_access,
)
from app.market_data.flow.enums import AggressorSide
from app.market_data.flow.models import (
    PersonalTradeFlowObservation,
    TradeFlowObservation,
)
from app.market_data.flow.normalization import (
    get_provider_trade_capability,
    normalize_trade_observation,
)
from app.market_data.flow.schemas import (
    RawTradeInput,
    NormalizedTradeObservation,
    TradeFlowClassificationResult,
    TradeFlowObservabilityMetrics,
    TradeFlowSummaryResponse,
)
from app.market_data.flow.trade_classifier import TradeFlowClassifier
from app.market_data.quality.enums import ValidationOutcome
from app.market_data.quality.quality_engine import MarketDataQualityEngine
from app.market_data.quality.schemas import NormalizedQuoteObservation, QualityValidationResult

logger = logging.getLogger(__name__)

# PostgreSQL allows 32,767 values per statement and a trade row has 25.
INSERT_CHUNK = 500


async def insert_trades(session: AsyncSession, rows: list[dict[str, Any]]) -> int:
    """Save shared trades together and commit. Returns how many the database could not accept."""
    rejected = 0
    for i in range(0, len(rows), INSERT_CHUNK):
        chunk = rows[i : i + INSERT_CHUNK]
        try:
            await session.execute(_insert_trades(chunk))
            await session.commit()
        except (DataError, IntegrityError):
            # One bad row must not lose the others, so save this group one at a time.
            await session.rollback()
            for row in chunk:
                try:
                    await session.execute(_insert_trades([row]))
                    await session.commit()
                except (DataError, IntegrityError) as exc:
                    await session.rollback()
                    rejected += 1
                    logger.error("Trade %s could not be saved: %s", row["trade_fingerprint"], exc.orig)
    return rejected


def _insert_trades(rows: list[dict[str, Any]]) -> Any:
    return (
        pg_insert(TradeFlowObservation)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_trade_flow_provider_fingerprint")
    )


class TradeFlowEventPublisher:
    """Publishes market_flow.trade_classified.v1 events with strict personal/shared stream isolation."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.redis = redis_client
        self.policy_service = policy_service
        self.published_count = 0

    async def publish_classified_trade(
        self,
        result: TradeFlowClassificationResult,
        *,
        requested_scope: DataAccessScope,
    ) -> str | None:
        is_personal = (
            result.data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            result.provider_code,
            purposes=[DataPurpose.INGESTION, DataPurpose.ANALYTICS],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )
        if self.redis is None:
            return None

        event_type = (
            EventType.PERSONAL_MARKET_FLOW_TRADE_CLASSIFIED
            if is_personal
            else EventType.MARKET_FLOW_TRADE_CLASSIFIED
        )
        event = AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            source_agent_id=result.provider_code,
            idempotency_key=f"flow:{result.provider_code}:{result.trade_fingerprint}",
            payload={
                "event_name": "market_flow.trade_classified.v1",
                "instrument_id": result.instrument_id,
                "provider_instrument_key": result.provider_instrument_key,
                "provider_code": result.provider_code,
                "trade_timestamp": result.source_timestamp.isoformat(),
                "aggressor_side": result.aggressor_side.value,
                "classification_method": result.classification_method.value,
                "confidence_score": result.confidence_score,
                "confidence_category": result.confidence_category.value,
                "trade_value": str(result.trade_value),
                "signed_trade_value": str(result.signed_trade_value),
                "data_classification": result.data_classification.value,
                "entitlement_reference": result.entitlement_reference,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal trade flow to shared stream.")

        entry_id = await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self.published_count += 1
        return str(entry_id)


class TradeFlowClassificationService:
    """Coordinates entitlement, normalization, quality validation, classification, persistence, and events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        quality_engine: MarketDataQualityEngine | None = None,
        classifier: TradeFlowClassifier | None = None,
        session: AsyncSession | None = None,
        event_publisher: TradeFlowEventPublisher | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.quality_engine = quality_engine or MarketDataQualityEngine()
        self.classifier = classifier or TradeFlowClassifier()
        self.session = session
        self.event_publisher = event_publisher
        # When set, shared trades are added here for `insert_trades` instead of being saved one by one.
        self.row_buffer: list[dict[str, Any]] | None = None
        self._recent_results: list[TradeFlowClassificationResult] = []

    def assess_quality(self, raw: RawTradeInput) -> QualityValidationResult:
        """Run the quality check on one trade.

        The check remembers what it has seen, so a second call for the same trade reports a
        duplicate. Pass the result to `process_trade` instead of checking twice.
        """
        return self._check_quality(normalize_trade_observation(raw))

    def _check_quality(self, obs: NormalizedTradeObservation) -> QualityValidationResult:
        return self.quality_engine.validate_quote(
            NormalizedQuoteObservation(
                observation_id=obs.observation_id,
                provider_code=obs.provider_code,
                instrument_id=obs.instrument_id,
                provider_instrument_key=obs.provider_instrument_key,
                exchange_code=obs.exchange,
                segment=obs.exchange,
                feed_mode=obs.feed_mode,
                event_type="trade",
                sequence_id=obs.source_sequence,
                trade_key=f"{obs.exchange_trade_id or ''}|{obs.trade_quantity}",
                ltp=obs.trade_price,
                ltq=int(obs.trade_quantity) if obs.trade_quantity == int(obs.trade_quantity) else None,
                bid_price=obs.bid_price_at_trade,
                ask_price=obs.ask_price_at_trade,
                source_timestamp_utc=obs.source_timestamp,
                received_timestamp=obs.received_timestamp,
                data_classification=obs.data_classification,
                entitlement_reference=obs.entitlement_reference,
            )
        )

    def remember(self, result: TradeFlowClassificationResult) -> None:
        """Keep a classified trade in the bounded recent list."""
        self._recent_results.append(result)
        if len(self._recent_results) > 1000:
            self._recent_results.pop(0)

    async def process_trade(
        self,
        raw: RawTradeInput,
        *,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
        quality_result: QualityValidationResult | None = None,
    ) -> TradeFlowClassificationResult | None:
        """Process a genuine trade observation through all 10 entitlement/quality/flow steps."""
        self.classifier.metrics.genuine_trades_received += 1
        cap = get_provider_trade_capability(raw.provider_code)
        if cap is not None and not cap.trade_level_supported:
            raise ValueError(
                f"Provider '{raw.provider_code}' does not expose verified trade-level executions: {cap.notes}"
            )

        is_personal = (
            raw.data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            raw.provider_code,
            purposes=[DataPurpose.INGESTION, DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        try:
            obs = normalize_trade_observation(raw)
        except ValueError:
            self.classifier.metrics.invalid_trades += 1
            raise
        self.classifier.metrics.successfully_normalized += 1

        q_res = quality_result or self._check_quality(obs)
        if q_res.outcome == ValidationOutcome.DUPLICATE:
            self.classifier.metrics.duplicate_trades += 1
            return None
        if q_res.outcome not in (ValidationOutcome.ACCEPTED, ValidationOutcome.ACCEPTED_WITH_WARNINGS):
            self.classifier.metrics.invalid_trades += 1
            return None

        result = self.classifier.classify(obs, validation_status=q_res.outcome.value)
        self.remember(result)

        if persist and self.session is not None:
            model_cls: Any = (
                PersonalTradeFlowObservation if is_personal else TradeFlowObservation
            )
            constraint_name = (
                "uq_personal_trade_flow_fingerprint"
                if is_personal
                else "uq_trade_flow_provider_fingerprint"
            )
            row = {
                "id": uuid4(),
                "trade_fingerprint": result.trade_fingerprint,
                "exchange_trade_id": result.exchange_trade_id,
                "instrument_id": result.instrument_id,
                "provider_instrument_key": result.provider_instrument_key,
                "provider_code": result.provider_code,
                "exchange": result.exchange,
                "source_timestamp": result.source_timestamp,
                "received_timestamp": result.received_timestamp,
                "trade_price": result.trade_price,
                "trade_quantity": result.trade_quantity,
                "trade_value": result.trade_value,
                "signed_trade_value": result.signed_trade_value,
                "aggressor_side": result.aggressor_side.value,
                "classification_method": result.classification_method.value,
                "confidence_score": result.confidence_score,
                "confidence_category": result.confidence_category.value,
                "bid_price_at_trade": result.bid_price_at_trade,
                "ask_price_at_trade": result.ask_price_at_trade,
                "quote_timestamp": result.quote_timestamp,
                "validation_status": result.validation_status,
                "data_classification": result.data_classification.value,
                "entitlement_reference": result.entitlement_reference,
                "provenance_metadata": obs.provenance_metadata,
                "created_at": datetime.now(timezone.utc),
            }
            if self.row_buffer is not None and not is_personal:
                self.row_buffer.append(row)
            else:
                stmt = pg_insert(model_cls).values([row]).on_conflict_do_nothing(constraint=constraint_name)
                await self.session.execute(stmt)
                await self.session.commit()

        if publish_event and self.event_publisher is not None:
            await self.event_publisher.publish_classified_trade(
                result,
                requested_scope=requested_scope,
            )

        return result

    def list_recent(
        self,
        *,
        instrument_key: str | None = None,
        provider_code: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> tuple[list[TradeFlowClassificationResult], int]:
        """Filter and paginate classified trades in memory (used alongside DB queries)."""
        filtered = self._recent_results
        if instrument_key:
            k = instrument_key.strip()
            filtered = [r for r in filtered if r.provider_instrument_key == k]
        if provider_code:
            p = provider_code.strip().upper()
            filtered = [r for r in filtered if r.provider_code == p]
        if start_time:
            filtered = [r for r in filtered if r.source_timestamp >= start_time]
        if end_time:
            filtered = [r for r in filtered if r.source_timestamp <= end_time]
        total = len(filtered)
        offset = (page - 1) * page_size
        return list(reversed(filtered))[offset : offset + page_size], total

    @staticmethod
    def summarize(results: list[TradeFlowClassificationResult]) -> TradeFlowSummaryResponse:
        """Compute decimal-safe classified trade-flow summary without discarding UNKNOWN."""
        summary = TradeFlowSummaryResponse()
        conf_counts: dict[str, int] = {}
        method_counts: dict[str, int] = {}

        for r in results:
            summary.total_trades += 1
            summary.total_trade_value += r.trade_value
            summary.signed_trade_value += r.signed_trade_value
            if r.aggressor_side == AggressorSide.BUY_INITIATED:
                summary.buy_initiated_count += 1
                summary.buy_initiated_value += r.trade_value
                summary.buy_initiated_quantity += r.trade_quantity
            elif r.aggressor_side == AggressorSide.SELL_INITIATED:
                summary.sell_initiated_count += 1
                summary.sell_initiated_value += r.trade_value
                summary.sell_initiated_quantity += r.trade_quantity
            else:
                summary.unknown_count += 1
                summary.unknown_value += r.trade_value
                summary.unknown_quantity += r.trade_quantity

            c_key = r.confidence_category.value
            conf_counts[c_key] = conf_counts.get(c_key, 0) + 1
            m_key = r.classification_method.value
            method_counts[m_key] = method_counts.get(m_key, 0) + 1
            if (
                summary.latest_observation_timestamp is None
                or r.source_timestamp > summary.latest_observation_timestamp
            ):
                summary.latest_observation_timestamp = r.source_timestamp

        summary.confidence_breakdown = conf_counts
        summary.method_breakdown = method_counts
        return summary

    def observability_metrics(self) -> TradeFlowObservabilityMetrics:
        """Return structured trade-flow observability counters."""
        return self.classifier.metrics.model_copy(deep=True)
