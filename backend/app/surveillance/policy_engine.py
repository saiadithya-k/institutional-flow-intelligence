"""AlertPolicyEngine evaluating validated signals against configurable deterministic rules."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from app.surveillance.enums import (
    AlertLifecycleState,
    AlertSeverity,
    PolicyCategory,
    ProvenanceKind,
    SurveillanceDirection,
)
from app.surveillance.schemas import (
    AlertPolicySchema,
    AlertPolicyUpdateRequest,
    SurveillancePreferenceSchema,
    ValidatedStockSignal,
)


def build_default_alert_policies() -> list[AlertPolicySchema]:
    """Build deterministic policies calibrated to M2.3.4/M2.3.8 0-100 scoring scales."""
    return [
        AlertPolicySchema(
            id=uuid4(),
            name="Unusual Buying Activity",
            category=PolicyCategory.UNUSUAL_BUYING_ACTIVITY,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=65.0,
            min_evidence_confidence=55.0,
            min_detectors=2,
            min_timeframes=1,
            persistence_windows=1,
            cooldown_seconds=300,
            severity=AlertSeverity.HIGH,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Unusual Selling Activity",
            category=PolicyCategory.UNUSUAL_SELLING_ACTIVITY,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=65.0,
            min_evidence_confidence=55.0,
            min_detectors=2,
            min_timeframes=1,
            persistence_windows=1,
            cooldown_seconds=300,
            severity=AlertSeverity.HIGH,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Increasing Flow Strength",
            category=PolicyCategory.INCREASING_FLOW_STRENGTH,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=60.0,
            min_evidence_confidence=50.0,
            min_detectors=1,
            min_timeframes=1,
            persistence_windows=1,
            cooldown_seconds=300,
            severity=AlertSeverity.MEDIUM,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Persistent Buying Activity",
            category=PolicyCategory.PERSISTENT_BUYING_ACTIVITY,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=65.0,
            min_evidence_confidence=55.0,
            min_detectors=2,
            min_timeframes=2,
            persistence_windows=2,
            cooldown_seconds=450,
            severity=AlertSeverity.HIGH,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Persistent Selling Activity",
            category=PolicyCategory.PERSISTENT_SELLING_ACTIVITY,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=65.0,
            min_evidence_confidence=55.0,
            min_detectors=2,
            min_timeframes=2,
            persistence_windows=2,
            cooldown_seconds=450,
            severity=AlertSeverity.HIGH,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Multi-Timeframe Confirmation",
            category=PolicyCategory.MULTI_TIMEFRAME_CONFIRMATION,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=65.0,
            min_evidence_confidence=55.0,
            min_detectors=1,
            min_timeframes=3,
            persistence_windows=1,
            cooldown_seconds=450,
            severity=AlertSeverity.CRITICAL,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Sudden Activity Deterioration",
            category=PolicyCategory.SUDDEN_ACTIVITY_DETERIORATION,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=0.0,
            min_evidence_confidence=0.0,
            min_detectors=0,
            min_timeframes=1,
            persistence_windows=1,
            cooldown_seconds=300,
            severity=AlertSeverity.MEDIUM,
        ),
        AlertPolicySchema(
            id=uuid4(),
            name="Watchlist Stock Activity",
            category=PolicyCategory.WATCHLIST_STOCK_ACTIVITY,
            policy_version="1.0.0",
            enabled=True,
            min_activity_score=60.0,
            min_evidence_confidence=50.0,
            min_detectors=1,
            min_timeframes=1,
            persistence_windows=1,
            cooldown_seconds=180,
            watchlist_only=True,
            severity=AlertSeverity.HIGH,
        ),
    ]


@dataclass
class PolicyMatch:
    policy: AlertPolicySchema
    fingerprint: str
    triggering_detector: str
    reason: str
    # How far the evidence allows the alert to go, and why. It never skips a step.
    target_state: AlertLifecycleState
    step_reasons: dict[AlertLifecycleState, str]


def assess_lifecycle(
    signal: ValidatedStockSignal, *, required_persistence: int
) -> tuple[AlertLifecycleState, dict[AlertLifecycleState, str]]:
    """Decide how far the evidence carries an alert: DETECTED, VALIDATING, CONFIRMED or ACTIVE.

    VALIDATING needs data that is not stale. CONFIRMED also needs a baseline of normal activity and
    independent support: two detectors or two timeframes that agree. ACTIVE also needs the activity to last over several data windows.
    """
    ev = signal.evidence
    steps: dict[AlertLifecycleState, str] = {}
    if ev.freshness == "STALE":
        return AlertLifecycleState.DETECTED, steps
    steps[AlertLifecycleState.VALIDATING] = (
        f"Checking the evidence. Data is {ev.freshness.lower()}; source reliability is {ev.source_reliability.lower()}."
    )
    confirmed = ev.supporting_detectors >= 2 or len(ev.agreeing_timeframes) >= 2
    outweighed = ev.opposing_detectors > ev.supporting_detectors or (
        len(ev.opposing_timeframes) > len(ev.agreeing_timeframes)
    )
    if not confirmed or outweighed or not ev.has_baseline or ev.freshness == "UNKNOWN":
        return AlertLifecycleState.VALIDATING, steps
    steps[AlertLifecycleState.CONFIRMED] = (
        f"Independent support: {ev.supporting_detectors} detector(s) and "
        f"{len(ev.agreeing_timeframes)} timeframe(s) agree."
    )
    if signal.persistence_windows < required_persistence:
        return AlertLifecycleState.CONFIRMED, steps
    steps[AlertLifecycleState.ACTIVE] = (
        f"The activity lasted {signal.persistence_windows} data windows (needs {required_persistence})."
    )
    return AlertLifecycleState.ACTIVE, steps


class AlertPolicyEngine:
    """Evaluates ValidatedStockSignal instances against per-user & default policies."""

    def __init__(self) -> None:
        self._policies: dict[UUID, AlertPolicySchema] = {p.id: p for p in build_default_alert_policies()}

    def list_policies(self, *, owner_user_id: UUID) -> list[AlertPolicySchema]:
        return [
            p
            for p in self._policies.values()
            if p.owner_user_id is None or p.owner_user_id == owner_user_id
        ]

    def update_policy(
        self,
        *,
        policy_id: UUID,
        owner_user_id: UUID,
        req: AlertPolicyUpdateRequest,
        is_admin: bool = False,
    ) -> AlertPolicySchema | None:
        pol = self._policies.get(policy_id)
        if pol is None:
            return None
        if pol.owner_user_id is not None and pol.owner_user_id != owner_user_id and not is_admin:
            return None
        if pol.owner_user_id is None and not is_admin:
            own = next(
                (
                    p
                    for p in self._policies.values()
                    if p.owner_user_id == owner_user_id and p.category == pol.category
                ),
                None,
            )
            if own is not None:
                changed = own.model_copy(update=req.model_dump(exclude_none=True))
                self._policies[own.id] = changed
                return changed
            # Clone a user-scoped override rather than mutating shared system default
            clone = pol.model_copy(
                update={
                    "id": uuid4(),
                    "owner_user_id": owner_user_id,
                    **req.model_dump(exclude_none=True),
                }
            )
            self._policies[clone.id] = clone
            return clone
        updated = pol.model_copy(update=req.model_dump(exclude_none=True))
        self._policies[updated.id] = updated
        return updated

    def load_saved(self, policy: AlertPolicySchema) -> None:
        """Replace the in-memory policy of the same owner and category with a saved one."""
        for pid, existing in list(self._policies.items()):
            if existing.category == policy.category and existing.owner_user_id == policy.owner_user_id:
                del self._policies[pid]
        self._policies[policy.id] = policy

    def evaluate(
        self,
        *,
        signal: ValidatedStockSignal,
        prefs: SurveillancePreferenceSchema,
    ) -> list[PolicyMatch]:
        if not prefs.alerts_enabled:
            return []
        if signal.symbol in {s.strip().upper() for s in prefs.muted_symbols}:
            return []
        if prefs.watchlist_only_alerts and not signal.watchlist_priority:
            return []
        if signal.data_provenance.kind == ProvenanceKind.UNAVAILABLE or signal.evidence.freshness == "STALE":
            return []
        if signal.direction == SurveillanceDirection.BUY and not prefs.buy_alerts_enabled:
            return []
        if signal.direction == SurveillanceDirection.SELL and not prefs.sell_alerts_enabled:
            return []

        # A detector that points the other way is not support for this signal.
        opposite = {
            SurveillanceDirection.BUY: SurveillanceDirection.SELL,
            SurveillanceDirection.SELL: SurveillanceDirection.BUY,
        }.get(signal.direction)
        active_detectors = [
            d
            for d in signal.detector_contributions
            if d.status == "TRIGGERED" and (opposite is None or d.direction != opposite)
        ]
        top_detector = active_detectors[0].detector_name if active_detectors else "flow_strength_engine"

        policies_by_cat: dict[PolicyCategory, AlertPolicySchema] = {}
        for pol in self._policies.values():
            if pol.owner_user_id is None:
                policies_by_cat.setdefault(pol.category, pol)
            elif pol.owner_user_id == prefs.owner_user_id:
                policies_by_cat[pol.category] = pol

        matches: list[PolicyMatch] = []
        for pol in policies_by_cat.values():
            if not pol.enabled:
                continue
            if pol.watchlist_only and not signal.watchlist_priority:
                continue

            min_score = max(pol.min_activity_score, prefs.min_activity_score) if pol.category != PolicyCategory.WATCHLIST_STOCK_ACTIVITY else pol.min_activity_score
            min_conf = max(pol.min_evidence_confidence, prefs.min_evidence_confidence) if pol.category != PolicyCategory.WATCHLIST_STOCK_ACTIVITY else pol.min_evidence_confidence

            matched, reason = self._check_category(
                pol=pol,
                signal=signal,
                min_score=min_score,
                min_conf=min_conf,
                active_detector_count=len(active_detectors),
                prefs=prefs,
            )
            if not matched:
                continue
            if pol.category == PolicyCategory.SUDDEN_ACTIVITY_DETERIORATION:
                target, steps = AlertLifecycleState.ACTIVE, {
                    AlertLifecycleState.VALIDATING: "Compared with the previous data window.",
                    AlertLifecycleState.CONFIRMED: "The drop is measured, not inferred.",
                    AlertLifecycleState.ACTIVE: reason,
                }
            else:
                target, steps = assess_lifecycle(
                    signal, required_persistence=max(pol.persistence_windows, prefs.min_persistence_windows)
                )
            fp = f"{signal.instrument_key}:{pol.category.value}:{signal.direction.value}"
            matches.append(
                PolicyMatch(
                    policy=pol,
                    fingerprint=fp,
                    triggering_detector=top_detector,
                    reason=reason,
                    target_state=target,
                    step_reasons=steps,
                )
            )
        # The general watchlist rule only adds noise when a more specific rule already matched.
        if len(matches) > 1:
            matches = [m for m in matches if m.policy.category != PolicyCategory.WATCHLIST_STOCK_ACTIVITY]
        return matches

    @staticmethod
    def _check_category(
        *,
        pol: AlertPolicySchema,
        signal: ValidatedStockSignal,
        min_score: float,
        min_conf: float,
        active_detector_count: int,
        prefs: SurveillancePreferenceSchema,
    ) -> tuple[bool, str]:
        score = signal.activity_score
        conf = signal.evidence_confidence
        dir_val = signal.direction

        if pol.category == PolicyCategory.SUDDEN_ACTIVITY_DETERIORATION:
            if (
                signal.previous_activity_score is not None
                and signal.previous_activity_score >= 65.0
                and signal.previous_activity_score - score >= 25.0
            ):
                return (
                    True,
                    f"Flow activity deteriorated sharply from {signal.previous_activity_score:.1f} to {score:.1f}.",
                )
            return False, ""

        if dir_val not in (SurveillanceDirection.BUY, SurveillanceDirection.SELL):
            return False, ""

        if score < min_score or conf < min_conf:
            return False, ""
        # A very strong score may stand alone, but only where it is known what is normal for this stock.
        may_stand_alone = signal.evidence.has_baseline and score >= min_score + 10.0
        if active_detector_count < pol.min_detectors and not may_stand_alone:
            return False, ""

        req_persist = max(pol.persistence_windows, prefs.min_persistence_windows) if pol.category in (
            PolicyCategory.PERSISTENT_BUYING_ACTIVITY,
            PolicyCategory.PERSISTENT_SELLING_ACTIVITY,
        ) else pol.persistence_windows

        if pol.category == PolicyCategory.UNUSUAL_BUYING_ACTIVITY:
            if dir_val != SurveillanceDirection.BUY:
                return False, ""
            reason = f"Unusual buying flow {score:.1f} >= {min_score:.1f} (confidence {conf:.1f}%, {active_detector_count} detectors)."
            return True, reason

        if pol.category == PolicyCategory.UNUSUAL_SELLING_ACTIVITY:
            if dir_val != SurveillanceDirection.SELL:
                return False, ""
            reason = f"Unusual selling flow {score:.1f} >= {min_score:.1f} (confidence {conf:.1f}%, {active_detector_count} detectors)."
            return True, reason

        if pol.category == PolicyCategory.INCREASING_FLOW_STRENGTH:
            if signal.previous_activity_score is not None and score - signal.previous_activity_score >= 10.0:
                reason = f"Flow strength accelerated from {signal.previous_activity_score:.1f} to {score:.1f}."
                return True, reason
            return False, ""

        if pol.category == PolicyCategory.PERSISTENT_BUYING_ACTIVITY:
            if dir_val == SurveillanceDirection.BUY and signal.persistence_windows >= req_persist:
                reason = f"Persistent buying flow across {signal.persistence_windows} windows ({score:.1f})."
                return True, reason
            return False, ""

        if pol.category == PolicyCategory.PERSISTENT_SELLING_ACTIVITY:
            if dir_val == SurveillanceDirection.SELL and signal.persistence_windows >= req_persist:
                reason = f"Persistent selling flow across {signal.persistence_windows} windows ({score:.1f})."
                return True, reason
            return False, ""

        if pol.category == PolicyCategory.MULTI_TIMEFRAME_CONFIRMATION:
            req_tfs = max(pol.min_timeframes, prefs.min_timeframes)
            if signal.confirmed_timeframes_count >= req_tfs:
                reason = f"Multi-timeframe {dir_val.value} alignment across {signal.confirmed_timeframes_count} timeframes."
                return True, reason
            return False, ""

        if pol.category == PolicyCategory.WATCHLIST_STOCK_ACTIVITY:
            reason = f"Priority watchlist {dir_val.value} activity detected ({score:.1f}, confidence {conf:.1f}%)."
            return True, reason

        return False, ""
