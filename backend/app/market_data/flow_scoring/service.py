"""Fail-closed service for M2.3.4 Flow Strength Scoring, DB persistence, and Redis events."""

from typing import Any
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.flow_scoring.models import (
    MarketFlowStrengthScore,
    MarketFlowStrengthScoreHistory,
    PersonalMarketFlowStrengthScore,
)
from app.market_data.flow_scoring.schemas import (
    FlowScoringInput,
    FlowStrengthMetrics,
    FlowStrengthScoreResult,
)
from app.market_data.flow_scoring.scoring import FlowStrengthScoringEngine
from app.market_data.institutional.schemas import DetectionInputContract


class FlowStrengthScoringService:
    """Orchestrates entitlement validation, scoring, isolated DB persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: FlowStrengthScoringEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or FlowStrengthScoringEngine()
        self.session = session
        self.redis = redis_client
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    async def score_window(
        self,
        *,
        scoring_input: FlowScoringInput,
        historical_windows: list[DetectionInputContract] | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
        is_recalculation: bool = False,
    ) -> FlowStrengthScoreResult:
        """Score a window under fail-closed DataAccessPolicyService enforcement."""
        agg = scoring_input.aggregate
        is_personal = (
            agg.data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            agg.provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        result = self.engine.score(
            scoring_input=scoring_input,
            historical_windows=historical_windows,
            is_recalculation=is_recalculation,
        )

        if persist and self.session is not None:
            await self._persist_score(result, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_score_events(result, is_personal=is_personal)
        return result

    async def _persist_score(self, res: FlowStrengthScoreResult, *, is_personal: bool) -> None:
        assert self.session is not None
        if is_personal or res.data_classification == DataClassification.PERSONAL_RESTRICTED:
            table = PersonalMarketFlowStrengthScore
            constraint = "uq_p_flow_strength_window"
        else:
            table = MarketFlowStrengthScore
            constraint = "uq_flow_strength_window"

        comp_vals = {
            "normalized_features": res.normalized_features,
            "contributions": [c.model_dump(mode="json") for c in res.component_contributions],
            "applied_caps": res.applied_caps,
            "missing_evidence": res.missing_evidence,
        }
        stmt = (
            pg_insert(table)
            .values(
                id=res.score_id,
                provider_code=res.provider_code,
                instrument_id=res.instrument_id,
                provider_instrument_key=res.provider_instrument_key,
                market=res.market,
                timeframe=res.timeframe,
                window_start=res.window_start,
                window_end=res.window_end,
                buying_strength=res.buying_strength,
                selling_strength=res.selling_strength,
                activity_intensity=res.activity_intensity,
                evidence_confidence=res.evidence_confidence,
                net_directional_bias=res.net_directional_bias,
                data_coverage=res.data_coverage,
                buying_band=res.buying_band.value,
                selling_band=res.selling_band.value,
                activity_intensity_band=res.activity_intensity_band.value,
                confidence_band=res.confidence_band.value,
                score_status=res.score_status.value,
                component_values=comp_vals,
                component_weights=res.component_weights,
                reason_codes=res.reason_codes,
                explanation=res.explanation,
                source_watermark=res.source_watermark,
                calculation_version=res.calculation_version,
                data_classification=res.data_classification.value,
                entitlement_reference=res.entitlement_reference,
            )
            .on_conflict_do_update(
                constraint=constraint,
                set_={
                    "buying_strength": res.buying_strength,
                    "selling_strength": res.selling_strength,
                    "activity_intensity": res.activity_intensity,
                    "evidence_confidence": res.evidence_confidence,
                    "net_directional_bias": res.net_directional_bias,
                    "data_coverage": res.data_coverage,
                    "buying_band": res.buying_band.value,
                    "selling_band": res.selling_band.value,
                    "activity_intensity_band": res.activity_intensity_band.value,
                    "confidence_band": res.confidence_band.value,
                    "score_status": res.score_status.value,
                    "component_values": comp_vals,
                    "component_weights": res.component_weights,
                    "reason_codes": res.reason_codes,
                    "explanation": res.explanation,
                    "source_watermark": res.source_watermark,
                },
            )
        )
        await self.session.execute(stmt)
        self.session.add(
            MarketFlowStrengthScoreHistory(
                id=uuid4(),
                score_id=res.score_id,
                provider_code=res.provider_code,
                provider_instrument_key=res.provider_instrument_key,
                timeframe=res.timeframe,
                window_start=res.window_start,
                buying_strength=res.buying_strength,
                selling_strength=res.selling_strength,
                activity_intensity=res.activity_intensity,
                evidence_confidence=res.evidence_confidence,
                net_directional_bias=res.net_directional_bias,
                score_status=res.score_status.value,
                data_classification=res.data_classification.value,
            )
        )
        await self.session.commit()

    async def _publish_score_events(
        self, res: FlowStrengthScoreResult, *, is_personal: bool
    ) -> None:
        assert self.redis is not None
        base_payload = {
            "instrument": res.provider_instrument_key,
            "market": res.market,
            "timeframe": res.timeframe,
            "window_start": res.window_start.isoformat(),
            "window_end": res.window_end.isoformat(),
            "buying_strength": res.buying_strength,
            "selling_strength": res.selling_strength,
            "activity_intensity": res.activity_intensity,
            "net_directional_bias": res.net_directional_bias,
            "evidence_confidence": res.evidence_confidence,
            "score_status": res.score_status.value,
            "reason_codes": res.reason_codes,
            "calculation_version": res.calculation_version,
            "source_watermark": res.source_watermark.isoformat() if res.source_watermark else None,
            "data_classification": res.data_classification.value,
        }

        if res.score_status in (ScoreStatus.INVALID, ScoreStatus.STALE, ScoreStatus.REBUILDING):
            ev_types = [
                EventType.PERSONAL_MARKET_FLOW_SCORE_INVALIDATED
                if is_personal
                else EventType.MARKET_FLOW_SCORE_INVALIDATED
            ]
        else:
            ev_types = [
                EventType.PERSONAL_MARKET_FLOW_STRENGTH_SCORE_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_STRENGTH_SCORE_UPDATED,
                EventType.PERSONAL_MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_ACTIVITY_INTENSITY_UPDATED,
            ]

        for ev_type in ev_types:
            idem_key = (
                f"flow_score:{ev_type.value}:{res.provider_code}:"
                f"{res.provider_instrument_key}:{res.timeframe}:{res.window_start.isoformat()}:"
                f"{res.score_status.value}"
            )
            if idem_key in self._published_keys:
                continue
            event = AgentEvent(
                event_type=ev_type,
                schema_version="1.0.0",
                source_agent_id=res.provider_code,
                idempotency_key=idem_key,
                payload=base_payload,
            )
            if is_personal and not event.stream_name.startswith("ifi:personal:"):
                raise ValueError("Refusing to publish personal flow score to shared Redis stream.")
            await self.redis.xadd(
                event.stream_name,
                event.to_stream_fields(),
                maxlen=10_000,
                approximate=True,
            )
            self._published_keys.add(idem_key)
            self.published_events += 1
            self.engine.metrics.published_events = self.published_events

    def metrics(self) -> FlowStrengthMetrics:
        m = self.engine.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
