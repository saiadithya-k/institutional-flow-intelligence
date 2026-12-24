"""AlertLifecycleManager implementing the 6-state lifecycle and deduplication."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.surveillance.enums import AlertLifecycleState, ProvenanceKind
from app.surveillance.policy_engine import PolicyMatch
from app.surveillance.schemas import (
    AlertHistoryEntrySchema,
    SurveillanceAlertSchema,
    ValidatedStockSignal,
)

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
            # Update existing open alert cleanly without spawning duplicates
            prev_state = existing_open.lifecycle_state
            target_state = prev_state
            transitions: list[AlertHistoryEntrySchema] = []
            newly_activated = False

            if prev_state == AlertLifecycleState.DETECTED:
                target_state = (
                    AlertLifecycleState.ACTIVE if match.should_activate_immediately else AlertLifecycleState.VALIDATING
                )
            elif prev_state == AlertLifecycleState.VALIDATING and match.should_activate_immediately:
                target_state = AlertLifecycleState.ACTIVE
            elif prev_state == AlertLifecycleState.CONFIRMED:
                target_state = AlertLifecycleState.ACTIVE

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
            existing_open.last_updated_at = now

            if target_state != prev_state:
                if target_state == AlertLifecycleState.ACTIVE and prev_state in (
                    AlertLifecycleState.DETECTED,
                    AlertLifecycleState.VALIDATING,
                ):
                    # Walk cleanly via CONFIRMED -> ACTIVE so audit log captures full lifecycle
                    conf_entry = self._append_history(
                        alert=existing_open,
                        prev_state=prev_state,
                        new_state=AlertLifecycleState.CONFIRMED,
                        detector=match.triggering_detector,
                        policy_version=match.policy.policy_version,
                        reason="Persistence and evidence gates verified.",
                        actor="surveillance_validator",
                        now=now,
                    )
                    transitions.append(conf_entry)
                    prev_for_active = AlertLifecycleState.CONFIRMED
                    newly_activated = True
                else:
                    prev_for_active = prev_state
                existing_open.lifecycle_state = target_state
                entry = self._append_history(
                    alert=existing_open,
                    prev_state=prev_for_active,
                    new_state=target_state,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason=match.reason,
                    actor="surveillance_engine",
                    now=now,
                )
                transitions.append(entry)
                if target_state == AlertLifecycleState.ACTIVE:
                    newly_activated = True
                    existing_open.cooldown_until = now + timedelta(seconds=cooldown_secs)
                    self._cooldowns[(owner_user_id, match.fingerprint)] = existing_open.cooldown_until

            return (existing_open if (transitions or score_changed) else None), transitions, newly_activated

        # Enforce cooldown on resolved/dismissed or recently active identical fingerprint
        cooldown_until = self._cooldowns.get((owner_user_id, match.fingerprint))
        if cooldown_until is not None and now < cooldown_until:
            return None, [], False

        access_scope = (
            DataAccessScope.PERSONAL
            if signal.data_classification.value == "PERSONAL_RESTRICTED"
            else DataAccessScope.PERSONAL
        )
        initial_state = (
            AlertLifecycleState.ACTIVE
            if match.should_activate_immediately
            else AlertLifecycleState.VALIDATING
        )
        alert_id = uuid4()
        cd_ts = now + timedelta(seconds=cooldown_secs)
        alert = SurveillanceAlertSchema(
            alert_id=alert_id,
            owner_user_id=owner_user_id,
            access_scope=access_scope,
            data_classification=signal.data_classification,
            fingerprint=match.fingerprint,
            symbol=signal.symbol,
            exchange=signal.exchange,
            market=signal.market,
            instrument_key=signal.instrument_key,
            direction=signal.direction,
            category=match.policy.category,
            severity=match.policy.severity,
            lifecycle_state=initial_state,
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
            is_read=False,
            first_detected_at=now,
            last_updated_at=now,
            cooldown_until=cd_ts,
        )
        self._alerts[alert_id] = alert
        self._cooldowns[(owner_user_id, match.fingerprint)] = cd_ts

        entries: list[AlertHistoryEntrySchema] = [
            self._append_history(
                alert=alert,
                prev_state=None,
                new_state=AlertLifecycleState.DETECTED,
                detector=match.triggering_detector,
                policy_version=match.policy.policy_version,
                reason=f"Initial threshold detected for {signal.instrument_key}.",
                actor="surveillance_engine",
                now=now,
            )
        ]
        if initial_state == AlertLifecycleState.ACTIVE:
            entries.append(
                self._append_history(
                    alert=alert,
                    prev_state=AlertLifecycleState.DETECTED,
                    new_state=AlertLifecycleState.VALIDATING,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason="Signal validation passed quality & detector checks.",
                    actor="surveillance_validator",
                    now=now,
                )
            )
            entries.append(
                self._append_history(
                    alert=alert,
                    prev_state=AlertLifecycleState.VALIDATING,
                    new_state=AlertLifecycleState.CONFIRMED,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason="Policy criteria confirmed.",
                    actor="alert_policy_engine",
                    now=now,
                )
            )
            entries.append(
                self._append_history(
                    alert=alert,
                    prev_state=AlertLifecycleState.CONFIRMED,
                    new_state=AlertLifecycleState.ACTIVE,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason=match.reason,
                    actor="surveillance_engine",
                    now=now,
                )
            )
        else:
            entries.append(
                self._append_history(
                    alert=alert,
                    prev_state=AlertLifecycleState.DETECTED,
                    new_state=AlertLifecycleState.VALIDATING,
                    detector=match.triggering_detector,
                    policy_version=match.policy.policy_version,
                    reason="Awaiting persistence across subsequent observation window.",
                    actor="surveillance_validator",
                    now=now,
                )
            )

        return alert, entries, initial_state == AlertLifecycleState.ACTIVE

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
            decayed = (
                signal.activity_score < resolution_threshold
                or (alert.direction != signal.direction and signal.direction.value in ("BUY", "SELL"))
                or signal.data_provenance.kind == ProvenanceKind.UNAVAILABLE
            )
            if not decayed:
                continue
            prev = alert.lifecycle_state
            alert.lifecycle_state = AlertLifecycleState.RESOLVED
            alert.resolved_at = now
            alert.last_updated_at = now
            alert.resolution_reason = (
                f"Activity subsided to {signal.activity_score:.1f} ({signal.direction.value})."
            )
            entry = self._append_history(
                alert=alert,
                prev_state=prev,
                new_state=AlertLifecycleState.RESOLVED,
                detector=alert.triggering_detector,
                policy_version=alert.policy_version,
                reason=alert.resolution_reason,
                actor="surveillance_engine",
                now=now,
            )
            resolved.append((alert, entry))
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
