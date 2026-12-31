"""AlertLifecycleManager implementing the 6-state lifecycle and deduplication."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.surveillance.enums import AlertLifecycleState, PolicyCategory, ProvenanceKind
from app.surveillance.policy_engine import PolicyMatch
from app.surveillance.schemas import (
    AlertHistoryEntrySchema,
    SurveillanceAlertSchema,
    ValidatedStockSignal,
)

MAX_CLOSED_IN_MEMORY = 500
_STEPS = [
    AlertLifecycleState.DETECTED,
    AlertLifecycleState.VALIDATING,
    AlertLifecycleState.CONFIRMED,
    AlertLifecycleState.ACTIVE,
]

OPEN_ALERT_STATES = frozenset({
    AlertLifecycleState.DETECTED,
    AlertLifecycleState.VALIDATING,
    AlertLifecycleState.CONFIRMED,
    AlertLifecycleState.ACTIVE,
})

ALLOWED_TRANSITIONS: dict[AlertLifecycleState, frozenset[AlertLifecycleState]] = {
    AlertLifecycleState.DETECTED: frozenset({
        AlertLifecycleState.VALIDATING,
        AlertLifecycleState.CONFIRMED,
        AlertLifecycleState.ACTIVE,
        AlertLifecycleState.RESOLVED,
        AlertLifecycleState.DISMISSED,
    }),
    AlertLifecycleState.VALIDATING: frozenset({
        AlertLifecycleState.CONFIRMED,
        AlertLifecycleState.ACTIVE,
        AlertLifecycleState.RESOLVED,
        AlertLifecycleState.DISMISSED,
    }),
    AlertLifecycleState.CONFIRMED: frozenset({
        AlertLifecycleState.ACTIVE,
        AlertLifecycleState.RESOLVED,
        AlertLifecycleState.DISMISSED,
    }),
    AlertLifecycleState.ACTIVE: frozenset({
        AlertLifecycleState.RESOLVED,
        AlertLifecycleState.DISMISSED,
    }),
    AlertLifecycleState.RESOLVED: frozenset(),
    AlertLifecycleState.DISMISSED: frozenset(),
}


class AlertLifecycleManager:
    """Manages 6-state alert transitions, cooldowns, deduplication, and immutable history."""

    def __init__(self) -> None:
        self._alerts: dict[UUID, SurveillanceAlertSchema] = {}
        self._history: dict[UUID, list[AlertHistoryEntrySchema]] = {}
        self._cooldowns: dict[tuple[UUID, str], datetime] = {}

    def process_match(
        self,
        *,
        owner_user_id: UUID,
        signal: ValidatedStockSignal,
        match: PolicyMatch,
        cooldown_override_seconds: int | None = None,
        now_ts: datetime | None = None,
    ) -> tuple[SurveillanceAlertSchema | None, list[AlertHistoryEntrySchema], bool]:
        """Create or update an alert with strict cooldown/dedup protection.

        Returns `(alert, new_history_entries, is_newly_activated)`.
        """
        now = now_ts or datetime.now(timezone.utc)
        existing_open = self._find_open_by_fingerprint(owner_user_id, match.fingerprint)
        cooldown_secs = cooldown_override_seconds if cooldown_override_seconds is not None else match.policy.cooldown_seconds

        if existing_open is not None:
            score_changed = abs(existing_open.activity_score - signal.activity_score) >= 0.5
            existing_open.activity_score = signal.activity_score
            existing_open.buying_score = signal.buying_score
            existing_open.selling_score = signal.selling_score
            existing_open.evidence_confidence = signal.evidence_confidence
            existing_open.activity_intensity = signal.activity_intensity
            existing_open.watchlist_priority = signal.watchlist_priority
            existing_open.detector_contributions = signal.detector_contributions
            existing_open.timeframe_confirmations = signal.timeframe_confirmations
            existing_open.data_provenance = signal.data_provenance
            existing_open.provenance_kind = signal.data_provenance.kind
            existing_open.evidence = signal.evidence
            existing_open.last_updated_at = now

            transitions = self._advance(existing_open, match, now=now)
            newly_activated = any(t.new_state == AlertLifecycleState.ACTIVE for t in transitions)
            if newly_activated:
                existing_open.cooldown_until = now + timedelta(seconds=cooldown_secs)
                self._cooldowns[(owner_user_id, match.fingerprint)] = existing_open.cooldown_until
            return (existing_open if (transitions or score_changed) else None), transitions, newly_activated

        # Enforce cooldown on resolved/dismissed or recently active identical fingerprint
        cooldown_until = self._cooldowns.get((owner_user_id, match.fingerprint))
        if cooldown_until is not None and now < cooldown_until:
            return None, [], False

        alert_id = uuid4()
        cd_ts = now + timedelta(seconds=cooldown_secs)
        alert = SurveillanceAlertSchema(
            alert_id=alert_id,
            owner_user_id=owner_user_id,
            access_scope=DataAccessScope.PERSONAL,  # An alert belongs to one user.
            data_classification=signal.data_classification,
            fingerprint=match.fingerprint,
            symbol=signal.symbol,
            exchange=signal.exchange,
            market=signal.market,
            instrument_key=signal.instrument_key,
            direction=signal.direction,
            category=match.policy.category,
            severity=match.policy.severity,
            lifecycle_state=AlertLifecycleState.DETECTED,
            activity_score=signal.activity_score,
            buying_score=signal.buying_score,
            selling_score=signal.selling_score,
            evidence_confidence=signal.evidence_confidence,
            activity_intensity=signal.activity_intensity,
            watchlist_priority=signal.watchlist_priority,
            triggering_detector=match.triggering_detector,
            policy_id=match.policy.id,
            policy_version=match.policy.policy_version,
            activation_reason=match.reason,
            detector_contributions=signal.detector_contributions,
            timeframe_confirmations=signal.timeframe_confirmations,
            data_provenance=signal.data_provenance,
            provenance_kind=signal.data_provenance.kind,
            evidence=signal.evidence,
            is_read=False,
            first_detected_at=now,
            last_updated_at=now,
            cooldown_until=cd_ts,
        )
        self._alerts[alert_id] = alert
        self._cooldowns[(owner_user_id, match.fingerprint)] = cd_ts

        entries = [
            self._append_history(
                alert=alert,
                prev_state=None,
                new_state=AlertLifecycleState.DETECTED,
                detector=match.triggering_detector,
                policy_version=match.policy.policy_version,
                reason=match.reason,
                actor="surveillance_engine",
                now=now,
            )
        ]
        entries.extend(self._advance(alert, match, now=now))
        self._drop_old_closed(owner_user_id)
        return alert, entries, alert.lifecycle_state == AlertLifecycleState.ACTIVE

    def _advance(self, alert: SurveillanceAlertSchema, match: PolicyMatch, *, now: datetime) -> list[AlertHistoryEntrySchema]:
        """Move the alert forward one step at a time, as far as the evidence allows, and record each reason."""
        entries: list[AlertHistoryEntrySchema] = []
        for state in _STEPS[_STEPS.index(alert.lifecycle_state) + 1 : _STEPS.index(match.target_state) + 1]:
            prev, alert.lifecycle_state = alert.lifecycle_state, state
            entries.append(
                self._append_history(
                    alert=alert,
                    prev_state=prev,
                    new_state=state,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason=match.step_reasons.get(state, match.reason),
                    actor="surveillance_validator",
                    now=now,
                )
            )
        return entries

    def _drop_old_closed(self, owner_user_id: UUID) -> None:
        """Keep the newest closed alerts in memory. All of them stay in the database."""
        closed = [
            a for a in self._alerts.values()
            if a.owner_user_id == owner_user_id and a.lifecycle_state not in OPEN_ALERT_STATES
        ]
        for a in sorted(closed, key=lambda x: x.last_updated_at)[: max(0, len(closed) - MAX_CLOSED_IN_MEMORY)]:
            self._alerts.pop(a.alert_id, None)
            self._history.pop(a.alert_id, None)

    def open_alerts(self) -> list[SurveillanceAlertSchema]:
        return [a for a in self._alerts.values() if a.lifecycle_state in OPEN_ALERT_STATES]

    def resolve_unwatched(
        self, *, owner_user_id: UUID, instrument_keys: list[str], now: datetime
    ) -> list[SurveillanceAlertSchema]:
        """Close the open alerts of stocks that left the watchlist, because nothing updates them any more."""
        out = []
        for alert in self._alerts.values():
            if (
                alert.owner_user_id == owner_user_id
                and alert.instrument_key in instrument_keys
                and alert.lifecycle_state in OPEN_ALERT_STATES
            ):
                self._resolve(alert, "The stock was removed from the watchlist.", now)
                out.append(alert)
        return out

    def _resolve(self, alert: SurveillanceAlertSchema, reason: str, now: datetime) -> AlertHistoryEntrySchema:
        prev = alert.lifecycle_state
        alert.lifecycle_state = AlertLifecycleState.RESOLVED
        alert.resolved_at = now
        alert.last_updated_at = now
        alert.resolution_reason = reason
        return self._append_history(
            alert=alert,
            prev_state=prev,
            new_state=AlertLifecycleState.RESOLVED,
            detector=alert.triggering_detector,
            policy_version=alert.policy_version,
            reason=reason,
            actor="surveillance_engine",
            now=now,
        )

    def auto_resolve_decayed(
        self,
        *,
        owner_user_id: UUID,
        signal: ValidatedStockSignal,
        resolution_threshold: float = 40.0,
        now_ts: datetime | None = None,
    ) -> list[tuple[SurveillanceAlertSchema, AlertHistoryEntrySchema]]:
        """Auto-resolve open alerts when signal fades or reverses direction."""
        now = now_ts or datetime.now(timezone.utc)
        resolved: list[tuple[SurveillanceAlertSchema, AlertHistoryEntrySchema]] = []
        for alert in list(self._alerts.values()):
            if alert.owner_user_id != owner_user_id or alert.instrument_key != signal.instrument_key:
                continue
            if alert.lifecycle_state not in OPEN_ALERT_STATES:
                continue
            if alert.category == PolicyCategory.SUDDEN_ACTIVITY_DETERIORATION and alert.first_detected_at == now:
                continue  # A drop alert reports low activity, so low activity must not close it at once.
            if signal.data_provenance.kind == ProvenanceKind.UNAVAILABLE:
                reason = "There is no usable data for this stock any more."
            elif signal.evidence.freshness == "STALE":
                reason = "No new data arrived, so the activity can no longer be confirmed."
            elif alert.direction != signal.direction and signal.direction.value in ("BUY", "SELL"):
                reason = f"The direction changed to {signal.direction.value}."
            elif signal.activity_score < resolution_threshold:
                reason = f"Activity fell to {signal.activity_score:.0f}, below {resolution_threshold:.0f}."
            else:
                continue
            resolved.append((alert, self._resolve(alert, reason, now)))
        return resolved

    def mark_read(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
    ) -> SurveillanceAlertSchema:
        alert = self.get_alert(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)
        alert.is_read = True
        alert.last_updated_at = datetime.now(timezone.utc)
        return alert

    def acknowledge(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        actor: str,
        note: str | None = None,
        allow_all: bool = False,
    ) -> tuple[SurveillanceAlertSchema, AlertHistoryEntrySchema]:
        alert = self.get_alert(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)
        now = datetime.now(timezone.utc)
        alert.is_read = True
        alert.acknowledged_at = now
        alert.acknowledged_by = actor
        alert.last_updated_at = now
        entry = self._append_history(
            alert=alert,
            prev_state=alert.lifecycle_state,
            new_state=alert.lifecycle_state,
            detector=alert.triggering_detector,
            policy_version=alert.policy_version,
            reason=note or "Acknowledged by operator.",
            actor=actor,
            now=now,
        )
        return alert, entry

    def transition(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        target_state: AlertLifecycleState,
        actor: str,
        reason: str,
        allow_all: bool = False,
    ) -> tuple[SurveillanceAlertSchema, AlertHistoryEntrySchema]:
        alert = self.get_alert(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)
        prev = alert.lifecycle_state
        if target_state not in ALLOWED_TRANSITIONS.get(prev, frozenset()):
            raise IFIException(
                status_code=409,
                error_code="INVALID_ALERT_TRANSITION",
                message=f"Cannot transition alert from {prev.value} to {target_state.value}.",
            )
        now = datetime.now(timezone.utc)
        alert.lifecycle_state = target_state
        alert.is_read = True
        alert.last_updated_at = now
        if target_state == AlertLifecycleState.RESOLVED:
            alert.resolved_at = now
            alert.resolution_reason = reason
        elif target_state == AlertLifecycleState.DISMISSED:
            alert.dismissed_at = now
            alert.resolution_reason = reason
        entry = self._append_history(
            alert=alert,
            prev_state=prev,
            new_state=target_state,
            detector=alert.triggering_detector,
            policy_version=alert.policy_version,
            reason=reason,
            actor=actor,
            now=now,
        )
        return alert, entry

    def get_alert(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
    ) -> SurveillanceAlertSchema:
        alert = self._alerts.get(alert_id)
        if alert is None or (not allow_all and alert.owner_user_id != owner_user_id):
            raise IFIException(status_code=404, error_code="ALERT_NOT_FOUND", message="Alert not found.")
        return alert

    def list_alerts(self, *, owner_user_id: UUID, allow_all: bool = False) -> list[SurveillanceAlertSchema]:
        return sorted(
            (a for a in self._alerts.values() if allow_all or a.owner_user_id == owner_user_id),
            key=lambda a: a.last_updated_at,
            reverse=True,
        )

    def get_history(
        self, *, alert_id: UUID, owner_user_id: UUID, allow_all: bool = False
    ) -> list[AlertHistoryEntrySchema]:
        self.get_alert(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)
        return list(self._history.get(alert_id, []))

    def _find_open_by_fingerprint(self, owner_user_id: UUID, fingerprint: str) -> SurveillanceAlertSchema | None:
        for alert in self._alerts.values():
            if (
                alert.owner_user_id == owner_user_id
                and alert.fingerprint == fingerprint
                and alert.lifecycle_state in OPEN_ALERT_STATES
            ):
                return alert
        return None

    def _append_history(
        self,
        *,
        alert: SurveillanceAlertSchema,
        prev_state: AlertLifecycleState | None,
        new_state: AlertLifecycleState,
        detector: str,
        policy_version: str,
        reason: str,
        actor: str,
        now: datetime,
    ) -> AlertHistoryEntrySchema:
        entry = AlertHistoryEntrySchema(
            alert_id=alert.alert_id,
            previous_state=prev_state,
            new_state=new_state,
            triggering_detector=detector,
            policy_version=policy_version,
            reason=reason,
            actor=actor,
            evidence_snapshot={
                "activity_score": alert.activity_score,
                "buying_score": alert.buying_score,
                "selling_score": alert.selling_score,
                "evidence_confidence": alert.evidence_confidence,
                "provenance_kind": alert.provenance_kind.value,
            },
            recorded_at=now,
        )
        self._history.setdefault(alert.alert_id, []).append(entry)
        return entry
