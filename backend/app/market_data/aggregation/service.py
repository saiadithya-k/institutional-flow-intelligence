"""Fail-closed service for M2.3.6 Sector & Market Aggregation, DB persistence, and Redis events."""

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.aggregation.engine import SectorMarketAggregationEngine
from app.market_data.aggregation.enums import AggregationStatus, WeightingMode
from app.market_data.aggregation.models import (
    MarketAggregationHistory,
    MarketMarketAggregation,
    MarketSectorAggregation,
    PersonalMarketAggregation,
    PersonalSectorAggregation,
)
from app.market_data.aggregation.schemas import (
    AggregationMetrics,
    CompanyFlowInput,
    MarketAggregationResult,
    SectorAggregationResult,
)


class SectorMarketAggregationService:
    """Orchestrates entitlement checks, sector/market aggregation, DB persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: SectorMarketAggregationEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or SectorMarketAggregationEngine()
        self.session = session
        self.redis = redis_client
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    async def evaluate_market(
        self,
        *,
        provider_code: str,
        market: str,
        currency: str,
        timeframe: str,
        company_inputs: list[CompanyFlowInput],
        evaluation_cutoff: datetime,
        requested_weighting: WeightingMode = WeightingMode.EQUAL_WEIGHT,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> MarketAggregationResult:
        """Evaluate sector & market aggregations under fail-closed DataAccessPolicyService."""
        is_personal = (
            data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        mkt_res = self.engine.evaluate_market(
            provider_code=provider_code,
            market=market,
            currency=currency,
            timeframe=timeframe,
            company_inputs=company_inputs,
            evaluation_cutoff=evaluation_cutoff,
            requested_weighting=requested_weighting,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

        if persist and self.session is not None:
            await self._persist_market(mkt_res, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_events(mkt_res, is_personal=is_personal)
        return mkt_res

    async def _persist_market(self, mkt: MarketAggregationResult, *, is_personal: bool) -> None:
        assert self.session is not None
        sec_table = PersonalSectorAggregation if is_personal else MarketSectorAggregation
        sec_uq = "uq_p_sec_agg_key" if is_personal else "uq_sec_agg_key"
        mkt_table = PersonalMarketAggregation if is_personal else MarketMarketAggregation
        mkt_uq = "uq_p_mkt_agg_key" if is_personal else "uq_mkt_agg_key"

        for sec in mkt.sector_results:
            stmt_s = (
                pg_insert(sec_table)
                .values(
                    id=sec.aggregation_id,
                    aggregation_key=sec.aggregation_key,
                    sector_id=sec.sector_id,
                    sector_name=sec.sector_name,
                    market=sec.market,
                    currency=sec.currency,
                    timeframe=sec.timeframe,
                    provider_code=sec.provider_code,
                    evaluation_cutoff=sec.evaluation_cutoff,
                    status=sec.status.value,
                    weighting_mode=sec.weighting_mode.value,
                    sector_buying_strength=sec.sector_buying_strength,
                    sector_selling_strength=sec.sector_selling_strength,
                    sector_net_directional_bias=sec.sector_net_directional_bias,
                    sector_activity_intensity=sec.sector_activity_intensity,
                    sector_evidence_confidence=sec.sector_evidence_confidence,
                    sector_confirmation_strength=sec.sector_confirmation_strength,
                    breadth_metrics=sec.breadth.model_dump(mode="json"),
                    concentration_metrics=sec.concentration.model_dump(mode="json"),
                    eligible_company_count=sec.eligible_company_count,
                    eligible_company_coverage=sec.eligible_company_coverage,
                    classification_coverage=sec.classification_coverage,
                    explanation=sec.explanation,
                    source_watermark=sec.source_watermark,
                    calculation_version=sec.calculation_version,
                    data_classification=sec.data_classification.value,
                    entitlement_reference=sec.entitlement_reference,
                )
                .on_conflict_do_update(
                    constraint=sec_uq,
                    set_={
                        "status": sec.status.value,
                        "sector_buying_strength": sec.sector_buying_strength,
                        "sector_selling_strength": sec.sector_selling_strength,
                        "sector_net_directional_bias": sec.sector_net_directional_bias,
                        "sector_activity_intensity": sec.sector_activity_intensity,
                        "sector_evidence_confidence": sec.sector_evidence_confidence,
                        "sector_confirmation_strength": sec.sector_confirmation_strength,
                        "breadth_metrics": sec.breadth.model_dump(mode="json"),
                        "concentration_metrics": sec.concentration.model_dump(mode="json"),
                        "eligible_company_count": sec.eligible_company_count,
                        "eligible_company_coverage": sec.eligible_company_coverage,
                        "explanation": sec.explanation,
                    },
                )
            )
            # Several instruments can update one cutoff, so use the id of the row that is kept.
            sec_id = (await self.session.execute(stmt_s.returning(sec_table.id))).scalar_one()
            self.session.add(
                MarketAggregationHistory(
                    id=uuid4(),
                    aggregation_id=sec_id,
                    aggregation_level="SECTOR",
                    market=sec.market,
                    sector_id=sec.sector_id,
                    timeframe=sec.timeframe,
                    status=sec.status.value,
                    net_directional_bias=sec.sector_net_directional_bias,
                    evidence_confidence=sec.sector_evidence_confidence,
                    data_classification=sec.data_classification.value,
                )
            )

        stmt_m = (
            pg_insert(mkt_table)
            .values(
                id=mkt.aggregation_id,
                aggregation_key=mkt.aggregation_key,
                market=mkt.market,
                currency=mkt.currency,
                timeframe=mkt.timeframe,
                provider_code=mkt.provider_code,
                evaluation_cutoff=mkt.evaluation_cutoff,
                status=mkt.status.value,
                weighting_mode=mkt.weighting_mode.value,
                market_buying_strength=mkt.market_buying_strength,
                market_selling_strength=mkt.market_selling_strength,
                market_net_directional_bias=mkt.market_net_directional_bias,
                market_activity_intensity=mkt.market_activity_intensity,
                market_evidence_confidence=mkt.market_evidence_confidence,
                market_confirmation_strength=mkt.market_confirmation_strength,
                breadth_metrics=mkt.breadth.model_dump(mode="json"),
                concentration_metrics=mkt.concentration.model_dump(mode="json"),
                eligible_sector_count=mkt.eligible_sector_count,
                data_coverage=mkt.data_coverage,
                classification_coverage=mkt.classification_coverage,
                explanation=mkt.explanation,
                source_watermark=mkt.source_watermark,
                calculation_version=mkt.calculation_version,
                data_classification=mkt.data_classification.value,
                entitlement_reference=mkt.entitlement_reference,
            )
            .on_conflict_do_update(
                constraint=mkt_uq,
                set_={
                    "status": mkt.status.value,
                    "market_buying_strength": mkt.market_buying_strength,
                    "market_selling_strength": mkt.market_selling_strength,
                    "market_net_directional_bias": mkt.market_net_directional_bias,
                    "market_activity_intensity": mkt.market_activity_intensity,
                    "market_evidence_confidence": mkt.market_evidence_confidence,
                    "market_confirmation_strength": mkt.market_confirmation_strength,
                    "breadth_metrics": mkt.breadth.model_dump(mode="json"),
                    "concentration_metrics": mkt.concentration.model_dump(mode="json"),
                    "eligible_sector_count": mkt.eligible_sector_count,
                    "data_coverage": mkt.data_coverage,
                    "explanation": mkt.explanation,
                },
            )
        )
        mkt_id = (await self.session.execute(stmt_m.returning(mkt_table.id))).scalar_one()
        self.session.add(
            MarketAggregationHistory(
                id=uuid4(),
                aggregation_id=mkt_id,
                aggregation_level="MARKET",
                market=mkt.market,
                sector_id=None,
                timeframe=mkt.timeframe,
                status=mkt.status.value,
                net_directional_bias=mkt.market_net_directional_bias,
                evidence_confidence=mkt.market_evidence_confidence,
                data_classification=mkt.data_classification.value,
            )
        )
        await self.session.commit()

    async def _publish_events(self, mkt: MarketAggregationResult, *, is_personal: bool) -> None:
        assert self.redis is not None
        for sec in mkt.sector_results:
            await self._emit_single(
                ev_type=(
                    EventType.PERSONAL_MARKET_FLOW_SECTOR_AGGREGATION_UPDATED
                    if is_personal
                    else EventType.MARKET_FLOW_SECTOR_AGGREGATION_UPDATED
                ),
                key=sec.aggregation_key,
                provider_code=sec.provider_code,
                payload={
                    "market": sec.market,
                    "sector_id": sec.sector_id,
                    "timeframe": sec.timeframe,
                    "evaluation_cutoff": sec.evaluation_cutoff.isoformat(),
                    "aggregation_version": sec.calculation_version,
                    "status": sec.status.value,
                    "coverage": sec.eligible_company_coverage,
                    "data_classification": sec.data_classification.value,
                },
                is_personal=is_personal,
            )

        if mkt.status in (AggregationStatus.INVALID, AggregationStatus.UNSUPPORTED_PROVIDER):
            mkt_ev = (
                EventType.PERSONAL_MARKET_FLOW_AGGREGATION_INVALIDATED
                if is_personal
                else EventType.MARKET_FLOW_AGGREGATION_INVALIDATED
            )
        elif mkt.status == AggregationStatus.DEGRADED:
            mkt_ev = (
                EventType.PERSONAL_MARKET_FLOW_AGGREGATION_DEGRADED
                if is_personal
                else EventType.MARKET_FLOW_AGGREGATION_DEGRADED
            )
        else:
            mkt_ev = (
                EventType.PERSONAL_MARKET_FLOW_MARKET_AGGREGATION_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_MARKET_AGGREGATION_UPDATED
            )

        await self._emit_single(
            ev_type=mkt_ev,
            key=mkt.aggregation_key,
            provider_code=mkt.provider_code,
            payload={
                "market": mkt.market,
                "timeframe": mkt.timeframe,
                "evaluation_cutoff": mkt.evaluation_cutoff.isoformat(),
                "aggregation_version": mkt.calculation_version,
                "status": mkt.status.value,
                "coverage": mkt.data_coverage,
                "data_classification": mkt.data_classification.value,
            },
            is_personal=is_personal,
        )

    async def _emit_single(
        self,
        *,
        ev_type: EventType,
        key: str,
        provider_code: str,
        payload: dict[str, Any],
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        idem = f"agg:{ev_type.value}:{key}:{payload['status']}"
        if idem in self._published_keys:
            return
        event = AgentEvent(
            event_type=ev_type,
            schema_version="1.0.0",
            source_agent_id=provider_code,
            idempotency_key=idem,
            payload=payload,
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal aggregation to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem)
        self.published_events += 1
        self.engine.metrics.published_events = self.published_events

    def metrics(self) -> AggregationMetrics:
        m = self.engine.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
