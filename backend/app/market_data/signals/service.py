"""Fail-closed service for M2.3.8 Signal & Alert Engine, DB persistence, and Redis events."""

from datetime import datetime
from collections.abc import Awaitable, Callable
import copy
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.signals.engine import InstitutionalFlowSignalEngine
from app.market_data.signals.enums import NotificationStatus, SignalLifecycleStatus
from app.market_data.signals.models import (
    MarketFlowAlertDeliveryLog,
    MarketFlowSignal,
    MarketFlowSignalHistory,
    PersonalFlowSignal,
    PersonalFlowSignalHistory,
)
from app.market_data.signals.schemas import (
    FlowSignalRecord,
    SignalEvaluationInput,
    SignalMetrics,
)


class InstitutionalFlowSignalService:
    """Orchestrates entitlement checks, signal evaluation, DB persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: InstitutionalFlowSignalEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or InstitutionalFlowSignalEngine()
        self.session = session
        self.redis = redis_client
        # Saves user actions when the service itself holds no session, as in the running app.
        self.save_hook: Callable[[list[FlowSignalRecord]], Awaitable[None]] | None = None
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    def _infer_provider_and_classification(
        self, eval_input: SignalEvaluationInput
    ) -> tuple[str, DataClassification]:
        if eval_input.company_score is not None:
            return eval_input.company_score.provider_code, eval_input.company_score.data_classification
        if eval_input.sector_aggregation is not None:
            return eval_input.sector_aggregation.provider_code, eval_input.sector_aggregation.data_classification
        if eval_input.market_aggregation is not None:
            return eval_input.market_aggregation.provider_code, eval_input.market_aggregation.data_classification
        return "UNKNOWN", DataClassification.LICENSED_RESTRICTED

    async def evaluate_signals(
        self,
        *,
        eval_input: SignalEvaluationInput,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> tuple[list[FlowSignalRecord], list[FlowSignalRecord]]:
        provider_code, data_cls = self._infer_provider_and_classification(eval_input)
        is_personal = (
            data_cls == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        triggered, invalidated = self.engine.evaluate(eval_input)
        all_changed = triggered + invalidated

        if persist and self.session is not None and all_changed:
            await self._persist_signals(all_changed, is_personal=is_personal)
        if publish_event and self.redis is not None:
            for sig in triggered:
                if sig.notification_status == NotificationStatus.DELIVERED:
                    await self._publish_signal_event(sig, is_personal=is_personal)
            for inv in invalidated:
                await self._publish_signal_event(inv, is_personal=is_personal)
        return triggered, invalidated

    def with_session(self, session: AsyncSession) -> "InstitutionalFlowSignalService":
        """Return a view that shares this service's engine but saves through the given session."""
        bound = copy.copy(self)
        bound.session = session
        return bound

    async def _save_user_change(self, rec: FlowSignalRecord, *, is_personal: bool) -> None:
        if self.session is not None:
            await self._persist_signals([rec], is_personal=is_personal)
        elif self.save_hook is not None and not is_personal:
            await self.save_hook([rec])

    async def acknowledge_signal(
        self, signal_id: UUID, *, actor: str, note: str | None = None, publish_event: bool = True
    ) -> FlowSignalRecord:
        rec = self.engine.lifecycle.acknowledge(signal_id, actor=actor, note=note)
        self.engine.metrics.signals_acknowledged += 1
        is_personal = rec.data_classification == DataClassification.PERSONAL_RESTRICTED
        await self._save_user_change(rec, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_signal_event(rec, is_personal=is_personal)
        return rec

    async def resolve_signal(
        self, signal_id: UUID, *, actor: str, note: str | None = None, publish_event: bool = True
    ) -> FlowSignalRecord:
        rec = self.engine.lifecycle.resolve(signal_id, actor=actor, note=note)
        self.engine.metrics.signals_resolved += 1
        is_personal = rec.data_classification == DataClassification.PERSONAL_RESTRICTED
        await self._save_user_change(rec, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_signal_event(rec, is_personal=is_personal)
        return rec

    async def expire_signals(self, *, now_ts: datetime, expiry_seconds: int = 3600) -> list[FlowSignalRecord]:
        expired = self.engine.lifecycle.expire_stale(now_ts=now_ts, expiry_seconds=expiry_seconds)
        self.engine.metrics.signals_expired += len(expired)
        for rec in expired:
            is_personal = rec.data_classification == DataClassification.PERSONAL_RESTRICTED
            if self.session is not None:
                await self._persist_signals([rec], is_personal=is_personal)
            if self.redis is not None:
                await self._publish_signal_event(rec, is_personal=is_personal)
        return expired

    async def _persist_signals(self, signals: list[FlowSignalRecord], *, is_personal: bool) -> None:
        assert self.session is not None
        sig_table = PersonalFlowSignal if is_personal else MarketFlowSignal
        hist_table = PersonalFlowSignalHistory if is_personal else MarketFlowSignalHistory

        for s in signals:
            stmt = (
                pg_insert(sig_table)
                .values(
                    id=s.signal_id,
                    fingerprint=s.fingerprint,
                    category=s.category.value,
                    entity_type=s.entity_type.value,
                    entity_id=s.entity_id,
                    provider_code=s.provider_code,
                    market=s.market,
                    currency=s.currency,
                    timeframe=s.timeframe,
                    direction=s.direction.value,
                    severity=s.severity.value,
                    lifecycle_status=s.lifecycle_status.value,
                    rule_id=s.rule_id,
                    rule_version=s.rule_version,
                    triggering_metrics=s.triggering_metrics,
                    evidence_confidence=s.evidence_confidence,
                    data_coverage=s.data_coverage,
                    trigger_count=s.trigger_count,
                    evaluation_timestamp=s.evaluation_timestamp,
                    acknowledged_by=s.acknowledged_by,
                    resolved_by=s.resolved_by,
                    notification_status=s.notification_status.value,
                    explanation=s.explanation,
                    calculation_version=s.calculation_version,
                    data_classification=s.data_classification.value,
                    entitlement_reference=s.entitlement_reference,
                )
                .on_conflict_do_update(
                    index_elements=["id"],
                    set_={
                        "severity": s.severity.value,
                        "lifecycle_status": s.lifecycle_status.value,
                        "triggering_metrics": s.triggering_metrics,
                        "evidence_confidence": s.evidence_confidence,
                        "data_coverage": s.data_coverage,
                        "trigger_count": s.trigger_count,
                        "evaluation_timestamp": s.evaluation_timestamp,
                        "acknowledged_by": s.acknowledged_by,
                        "resolved_by": s.resolved_by,
                        "notification_status": s.notification_status.value,
                        "explanation": s.explanation,
                    },
                )
            )
            await self.session.execute(stmt)
            if s.history:
                last_h = s.history[-1]
                self.session.add(
                    hist_table(
                        id=uuid4(),
                        signal_id=s.signal_id,
                        previous_status=last_h.previous_status.value if last_h.previous_status else None,
                        new_status=last_h.new_status.value,
                        severity=last_h.severity.value,
                        reason=last_h.reason,
                        actor=last_h.actor,
                        recorded_at=last_h.timestamp,
                    )
                )
            self.session.add(
                MarketFlowAlertDeliveryLog(
                    id=uuid4(),
                    signal_id=s.signal_id,
                    fingerprint=s.fingerprint,
                    event_type=s.lifecycle_status.value,
                    status=s.notification_status.value,
                    reason=f"Lifecycle={s.lifecycle_status.value}",
                    data_classification=s.data_classification.value,
                )
            )
        await self.session.commit()

    async def _publish_signal_event(self, s: FlowSignalRecord, *, is_personal: bool) -> None:
        assert self.redis is not None
        st = s.lifecycle_status
        if st == SignalLifecycleStatus.DETECTED:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_DETECTED if is_personal else EventType.MARKET_FLOW_SIGNAL_DETECTED
        elif st == SignalLifecycleStatus.ACKNOWLEDGED:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_ACKNOWLEDGED if is_personal else EventType.MARKET_FLOW_SIGNAL_ACKNOWLEDGED
        elif st == SignalLifecycleStatus.RESOLVED:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_RESOLVED if is_personal else EventType.MARKET_FLOW_SIGNAL_RESOLVED
        elif st == SignalLifecycleStatus.INVALIDATED:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_INVALIDATED if is_personal else EventType.MARKET_FLOW_SIGNAL_INVALIDATED
        elif st == SignalLifecycleStatus.EXPIRED:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_EXPIRED if is_personal else EventType.MARKET_FLOW_SIGNAL_EXPIRED
        elif st == SignalLifecycleStatus.STRENGTHENING:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_ESCALATED if is_personal else EventType.MARKET_FLOW_SIGNAL_ESCALATED
        else:
            ev_t = EventType.PERSONAL_MARKET_FLOW_SIGNAL_UPDATED if is_personal else EventType.MARKET_FLOW_SIGNAL_UPDATED

        idem = f"sig:{ev_t.value}:{s.signal_id}:{s.lifecycle_status.value}:{s.trigger_count}"
        if idem in self._published_keys:
            return
        event = AgentEvent(
            event_type=ev_t,
            schema_version="1.0.0",
            source_agent_id=s.provider_code,
            idempotency_key=idem,
            payload={
                "signal_id": str(s.signal_id),
                "category": s.category.value,
                "entity_type": s.entity_type.value,
                "entity_id": s.entity_id,
                "market": s.market,
                "direction": s.direction.value,
                "severity": s.severity.value,
                "lifecycle_status": s.lifecycle_status.value,
                "evidence_confidence": s.evidence_confidence,
                "data_coverage": s.data_coverage,
                "calculation_version": s.calculation_version,
                "data_classification": s.data_classification.value,
            },
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal signal to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem)
        self.published_events += 1
        self.engine.metrics.published_events = self.published_events

    def metrics(self) -> SignalMetrics:
        m = self.engine.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
