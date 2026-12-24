"""Fail-closed service for M2.3.5 Multi-Timeframe Confirmation, DB persistence, and Redis events."""

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.confirmation.engine import MultiTimeframeConfirmationEngine
from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
)
from app.market_data.confirmation.models import (
    MarketFlowConfirmation,
    MarketFlowConfirmationHistory,
    PersonalMarketFlowConfirmation,
)
from app.market_data.confirmation.schemas import (
    ConfirmationMetrics,
    MultiTimeframeConfirmationResult,
)
from app.market_data.flow_scoring.schemas import FlowStrengthScoreResult


class MultiTimeframeConfirmationService:
    """Orchestrates entitlement checks, M2.3.5 evaluation, isolated DB persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: MultiTimeframeConfirmationEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or MultiTimeframeConfirmationEngine()
        self.session = session
        self.redis = redis_client
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    async def evaluate_confirmation(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        market: str,
        exchange: str,
        scores: list[FlowStrengthScoreResult],
        evaluation_cutoff: datetime,
        instrument_id: int | None = None,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
        previous_scores: dict[str, FlowStrengthScoreResult] | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> MultiTimeframeConfirmationResult:
        """Evaluate multi-timeframe confirmation under fail-closed DataAccessPolicyService."""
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

        result = self.engine.evaluate(
            provider_code=provider_code,
            instrument_key=instrument_key,
            market=market,
            exchange=exchange,
            scores=scores,
            evaluation_cutoff=evaluation_cutoff,
            instrument_id=instrument_id,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
            previous_scores=previous_scores,
        )

        if persist and self.session is not None:
            await self._persist_confirmation(result, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_confirmation_event(result, is_personal=is_personal)
        return result

    async def _persist_confirmation(
        self, res: MultiTimeframeConfirmationResult, *, is_personal: bool
    ) -> None:
        assert self.session is not None
        if is_personal or res.data_classification == DataClassification.PERSONAL_RESTRICTED:
            table = PersonalMarketFlowConfirmation
            constraint = "uq_p_flow_conf_key"
        else:
            table = MarketFlowConfirmation
            constraint = "uq_flow_conf_key"

        score_refs = [
            e.model_dump(mode="json")
            for e in res.timeframe_evaluations
        ]
        conflict_dicts = [c.model_dump(mode="json") for c in res.conflicts]
        stmt = (
            pg_insert(table)
            .values(
                id=res.confirmation_id,
                confirmation_key=res.confirmation_key,
                provider_code=res.provider_code,
                instrument_id=res.instrument_id,
                provider_instrument_key=res.provider_instrument_key,
                market=res.market,
                evaluation_cutoff=res.evaluation_cutoff,
                overall_direction=res.overall_direction.value,
                confirmation_category=res.confirmation_category.value,
                buying_confirmation_strength=res.buying_confirmation_strength,
                selling_confirmation_strength=res.selling_confirmation_strength,
                overall_confirmation_strength=res.overall_confirmation_strength,
                evidence_confidence=res.evidence_confidence,
                buy_agreement_pct=res.buy_agreement_pct,
                sell_agreement_pct=res.sell_agreement_pct,
                eligible_timeframe_count=res.eligible_timeframe_count,
                missing_timeframe_count=res.missing_timeframe_count,
                unsupported_timeframe_count=res.unsupported_timeframe_count,
                lifecycle_status=res.lifecycle_status.value,
                short_term_bias=res.short_term_bias.model_dump(mode="json"),
                medium_term_bias=res.medium_term_bias.model_dump(mode="json"),
                long_term_bias=res.long_term_bias.model_dump(mode="json"),
                conflict_details=conflict_dicts,
                contributing_score_refs=score_refs,
                explanation=res.explanation,
                source_watermark=res.source_watermark,
                calculation_version=res.calculation_version,
                data_classification=res.data_classification.value,
                entitlement_reference=res.entitlement_reference,
            )
            .on_conflict_do_update(
                constraint=constraint,
                set_={
                    "overall_direction": res.overall_direction.value,
                    "confirmation_category": res.confirmation_category.value,
                    "buying_confirmation_strength": res.buying_confirmation_strength,
                    "selling_confirmation_strength": res.selling_confirmation_strength,
                    "overall_confirmation_strength": res.overall_confirmation_strength,
                    "evidence_confidence": res.evidence_confidence,
                    "buy_agreement_pct": res.buy_agreement_pct,
                    "sell_agreement_pct": res.sell_agreement_pct,
                    "eligible_timeframe_count": res.eligible_timeframe_count,
                    "missing_timeframe_count": res.missing_timeframe_count,
                    "unsupported_timeframe_count": res.unsupported_timeframe_count,
                    "lifecycle_status": res.lifecycle_status.value,
                    "short_term_bias": res.short_term_bias.model_dump(mode="json"),
                    "medium_term_bias": res.medium_term_bias.model_dump(mode="json"),
                    "long_term_bias": res.long_term_bias.model_dump(mode="json"),
                    "conflict_details": conflict_dicts,
                    "contributing_score_refs": score_refs,
                    "explanation": res.explanation,
                    "source_watermark": res.source_watermark,
                },
            )
        )
        await self.session.execute(stmt)
        self.session.add(
            MarketFlowConfirmationHistory(
                id=uuid4(),
                confirmation_id=res.confirmation_id,
                provider_code=res.provider_code,
                provider_instrument_key=res.provider_instrument_key,
                overall_direction=res.overall_direction.value,
                confirmation_category=res.confirmation_category.value,
                overall_confirmation_strength=res.overall_confirmation_strength,
                evidence_confidence=res.evidence_confidence,
                lifecycle_status=res.lifecycle_status.value,
                data_classification=res.data_classification.value,
            )
        )
        await self.session.commit()

    async def _publish_confirmation_event(
        self, res: MultiTimeframeConfirmationResult, *, is_personal: bool
    ) -> None:
        assert self.redis is not None
        if res.lifecycle_status == ConfirmationLifecycleStatus.INVALIDATED:
            ev_type = (
                EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_INVALIDATED
                if is_personal
                else EventType.MARKET_FLOW_CONFIRMATION_INVALIDATED
            )
        elif res.lifecycle_status == ConfirmationLifecycleStatus.EXPIRED:
            ev_type = (
                EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_EXPIRED
                if is_personal
                else EventType.MARKET_FLOW_CONFIRMATION_EXPIRED
            )
        elif res.confirmation_category == ConfirmationCategory.MIXED_OR_CONFLICTED:
            ev_type = (
                EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_CONFLICTED
                if is_personal
                else EventType.MARKET_FLOW_CONFIRMATION_CONFLICTED
            )
        else:
            ev_type = (
                EventType.PERSONAL_MARKET_FLOW_CONFIRMATION_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_CONFIRMATION_UPDATED
            )

        idem_key = (
            f"conf:{ev_type.value}:{res.confirmation_key}:"
            f"{res.confirmation_category.value}:{res.lifecycle_status.value}"
        )
        if idem_key in self._published_keys:
            return

        event = AgentEvent(
            event_type=ev_type,
            schema_version="1.0.0",
            source_agent_id=res.provider_code,
            idempotency_key=idem_key,
            payload={
                "instrument": res.provider_instrument_key,
                "market": res.market,
                "evaluation_cutoff": res.evaluation_cutoff.isoformat(),
                "overall_direction": res.overall_direction.value,
                "confirmation_category": res.confirmation_category.value,
                "buying_confirmation_strength": res.buying_confirmation_strength,
                "selling_confirmation_strength": res.selling_confirmation_strength,
                "overall_confirmation_strength": res.overall_confirmation_strength,
                "buy_agreement_pct": res.buy_agreement_pct,
                "sell_agreement_pct": res.sell_agreement_pct,
                "short_term_bias": res.short_term_bias.direction.value,
                "medium_term_bias": res.medium_term_bias.direction.value,
                "long_term_bias": res.long_term_bias.direction.value,
                "confidence": res.evidence_confidence,
                "eligible_timeframe_count": res.eligible_timeframe_count,
                "missing_timeframe_count": res.missing_timeframe_count,
                "conflicts": [c.conflict_type.value for c in res.conflicts],
                "lifecycle_status": res.lifecycle_status.value,
                "calculation_version": res.calculation_version,
                "data_classification": res.data_classification.value,
                "source_watermark": res.source_watermark.isoformat() if res.source_watermark else None,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal confirmation to shared Redis stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem_key)
        self.published_events += 1
        self.engine.metrics.published_events = self.published_events

    def metrics(self) -> ConfirmationMetrics:
        m = self.engine.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
