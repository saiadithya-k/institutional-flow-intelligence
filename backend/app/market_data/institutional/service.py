"""Service orchestrating entitlement checks, institutional detection, persistence, and events."""

from datetime import datetime, timezone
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
from app.market_data.flow.schemas import TradeFlowClassificationResult
from app.market_data.institutional.engine import InstitutionalActivityEngine
from app.market_data.institutional.enums import CandidateLifecycleStatus
from app.market_data.institutional.models import (
    InstitutionalActivityCandidate,
    InstitutionalActivityEvidence,
    InstitutionalActivityHistory,
    PersonalInstitutionalActivityCandidate,
)
from app.market_data.institutional.schemas import (
    DetectionInputContract,
    DetectorEvidenceRecord,
    InstitutionalActivityCandidateSchema,
    InstitutionalDetectionMetrics,
)


class InstitutionalActivityService:
    """Coordinates fail-closed entitlement, detection, isolated persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: InstitutionalActivityEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Redis | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or InstitutionalActivityEngine()
        self.session = session
        self.redis = redis_client
        self.published_events: int = 0

    async def process_window(
        self,
        *,
        current: DetectionInputContract,
        historical_windows: list[DetectionInputContract],
        recent_trades: list[TradeFlowClassificationResult] | None = None,
        baseline_trades: list[TradeFlowClassificationResult] | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> tuple[InstitutionalActivityCandidateSchema | None, list[DetectorEvidenceRecord]]:
        """Run M2.3.3 detection under fail-closed DataAccessPolicyService enforcement."""
        is_personal = (
            current.data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            current.provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        cand, evidence = self.engine.evaluate(
            current=current,
            historical_windows=historical_windows,
            recent_trades=recent_trades,
            baseline_trades=baseline_trades,
        )
        if cand is None:
            return None, evidence

        if persist and self.session is not None:
            await self._persist_candidate(cand, evidence, is_personal=is_personal)

        if publish_event and self.redis is not None:
            await self._publish_candidate_event(cand, is_personal=is_personal)

        return cand, evidence

    async def expire_inactive(
        self, *, now: datetime, persist: bool = True
    ) -> list[InstitutionalActivityCandidateSchema]:
        """Resolve shared candidates that have gone quiet, and save the change."""
        expired = self.engine.expire_inactive(now=now)
        if persist and self.session is not None:
            for cand in expired:
                if cand.data_classification != DataClassification.PERSONAL_RESTRICTED:
                    await self._persist_candidate(cand, [], is_personal=False)
        return expired

    async def _persist_candidate(
        self,
        cand: InstitutionalActivityCandidateSchema,
        evidence: list[DetectorEvidenceRecord],
        *,
        is_personal: bool,
    ) -> None:
        assert self.session is not None
        model_cls: Any = (
            PersonalInstitutionalActivityCandidate
            if is_personal
            else InstitutionalActivityCandidate
        )
        uq_name = "uq_p_inst_cand_key" if is_personal else "uq_inst_cand_key"
        row = {
            "id": cand.candidate_id,
            "candidate_key": cand.candidate_key,
            "provider_code": cand.provider_code,
            "instrument_id": cand.instrument_id,
            "provider_instrument_key": cand.provider_instrument_key,
            "market": cand.market,
            "timeframe": cand.timeframe,
            "candidate_type": cand.candidate_type.value,
            "direction": cand.direction.value,
            "lifecycle_status": cand.lifecycle_status.value,
            "confidence_score": cand.confidence_score,
            "confidence_category": cand.confidence_category.value,
            "first_detected_at": cand.first_detected_at,
            "last_updated_at": cand.last_updated_at,
            "source_watermark": cand.source_watermark,
            "calculation_version": cand.calculation_version,
            "evidence_categories": cand.evidence_categories,
            "data_classification": cand.data_classification.value,
            "entitlement_reference": cand.entitlement_reference,
            "created_at": datetime.now(timezone.utc),
        }
        stmt = pg_insert(model_cls).values([row])
        stmt = stmt.on_conflict_do_update(
            constraint=uq_name,
            set_={
                "lifecycle_status": stmt.excluded.lifecycle_status,
                "confidence_score": stmt.excluded.confidence_score,
                "confidence_category": stmt.excluded.confidence_category,
                "last_updated_at": stmt.excluded.last_updated_at,
                "source_watermark": stmt.excluded.source_watermark,
                "evidence_categories": stmt.excluded.evidence_categories,
            },
        )
        # A pattern that comes back reuses its saved row, so link the evidence to that row's id.
        cand.candidate_id = (await self.session.execute(stmt.returning(model_cls.id))).scalar_one()

        for ev in evidence:
            self.session.add(
                InstitutionalActivityEvidence(
                    id=ev.evidence_id,
                    candidate_id=cand.candidate_id,
                    detector_name=ev.detector_name,
                    evidence_category=ev.evidence_category,
                    status=ev.status.value,
                    direction=ev.direction.value,
                    observed_metric=ev.observed_metric,
                    baseline_metric=ev.baseline_metric,
                    measured_deviation=ev.measured_deviation,
                    confidence_score=ev.confidence_score,
                    reason_codes=ev.reason_codes,
                    extra_metadata=ev.metadata,
                    detection_timestamp=ev.detection_timestamp,
                )
            )
        if cand.history:
            last_h = cand.history[-1]
            self.session.add(
                InstitutionalActivityHistory(
                    id=uuid4(),
                    candidate_id=cand.candidate_id,
                    previous_status=last_h.previous_status.value if last_h.previous_status else None,
                    new_status=last_h.new_status.value,
                    confidence_score=last_h.confidence_score,
                    reason=last_h.reason,
                    recorded_at=last_h.timestamp,
                )
            )
        await self.session.commit()

    async def _publish_candidate_event(
        self,
        cand: InstitutionalActivityCandidateSchema,
        *,
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        if cand.lifecycle_status == CandidateLifecycleStatus.DETECTED:
            ev_type = (
                EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_DETECTED
                if is_personal
                else EventType.INSTITUTIONAL_CANDIDATE_DETECTED
            )
        elif cand.lifecycle_status == CandidateLifecycleStatus.RESOLVED:
            ev_type = (
                EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_RESOLVED
                if is_personal
                else EventType.INSTITUTIONAL_CANDIDATE_RESOLVED
            )
        else:
            ev_type = (
                EventType.PERSONAL_INSTITUTIONAL_CANDIDATE_UPDATED
                if is_personal
                else EventType.INSTITUTIONAL_CANDIDATE_UPDATED
            )

        event = AgentEvent(
            event_type=ev_type,
            schema_version="1.0.0",
            source_agent_id=cand.provider_code,
            idempotency_key=f"cand:{cand.candidate_key}:{cand.last_updated_at.isoformat()}:{cand.lifecycle_status.value}",
            payload={
                "candidate_id": str(cand.candidate_id),
                "instrument_key": cand.provider_instrument_key,
                "market": cand.market,
                "candidate_type": cand.candidate_type.value,
                "direction": cand.direction.value,
                "confidence_score": cand.confidence_score,
                "confidence_category": cand.confidence_category.value,
                "lifecycle_status": cand.lifecycle_status.value,
                "timeframe": cand.timeframe,
                "evidence_categories": cand.evidence_categories,
                "source_watermark": cand.source_watermark.isoformat() if cand.source_watermark else None,
                "calculation_version": cand.calculation_version,
                "data_classification": cand.data_classification.value,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal institutional candidate to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self.published_events += 1

    def metrics(self) -> InstitutionalDetectionMetrics:
        return self.engine.metrics.model_copy(deep=True)
