"""Deterministic signal lifecycle management with reactivation & immediate invalidation."""

from collections import deque
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.market_data.signals.enums import (
    SignalLifecycleStatus,
    SignalSeverity,
)
from app.market_data.signals.schemas import (
    FlowSignalRecord,
    SignalHistoryEntry,
)

_TERMINAL_STATES = {
    SignalLifecycleStatus.RESOLVED,
    SignalLifecycleStatus.INVALIDATED,
    SignalLifecycleStatus.EXPIRED,
}

MAX_SIGNALS = 5_000
# Latest status changes kept per signal. The database keeps all of them.
MAX_HISTORY_ENTRIES = 100


class SignalLifecycleManager:
    """Manages active & historical signals, deduplication by fingerprint, and state transitions."""

    def __init__(self) -> None:
        self._active_by_fp: dict[str, FlowSignalRecord] = {}
        self._by_id: dict[UUID, FlowSignalRecord] = {}
        self._resolved_archive: deque[FlowSignalRecord] = deque(maxlen=1_000)

    def drop_old_signals(self) -> None:
        """Forget the oldest finished signals above the limit. Open signals are always kept."""
        excess = len(self._by_id) - MAX_SIGNALS
        if excess <= 0:
            return
        finished = [r for r in self._by_id.values() if r.lifecycle_status in _TERMINAL_STATES]
        # Drop a batch, so that this does not run again for every new signal.
        for rec in finished[: excess + MAX_SIGNALS // 10]:
            del self._by_id[rec.signal_id]
            if self._active_by_fp.get(rec.fingerprint) is rec:
                del self._active_by_fp[rec.fingerprint]

    def upsert_trigger(
        self,
        *,
        candidate_signal: FlowSignalRecord,
        observed_value: float,
        severity_reason: str,
    ) -> tuple[FlowSignalRecord, bool, bool, bool]:
        """Insert or update an active signal. Returns (record, is_new, is_escalated, is_reactivation)."""
        existing = self._active_by_fp.get(candidate_signal.fingerprint)
        ts = candidate_signal.evaluation_timestamp

        # If previously resolved/expired/invalidated, archive it and create a new signal with reactivation note
        if existing is None or existing.lifecycle_status in _TERMINAL_STATES:
            is_reactivation = existing is not None
            hist_reason = (
                f"Reactivated after prior {existing.lifecycle_status.value} signal {existing.signal_id}; {severity_reason}"
                if existing is not None
                else f"Initial detection; {severity_reason}"
            )
            rec = candidate_signal.model_copy(
                update={
                    "signal_id": uuid4(),
                    "lifecycle_status": SignalLifecycleStatus.DETECTED,
                    "first_detected_at": ts,
                    "last_updated_at": ts,
                    "trigger_count": 1,
                    "history": [
                        SignalHistoryEntry(
                            timestamp=ts,
                            previous_status=None,
                            new_status=SignalLifecycleStatus.DETECTED,
                            severity=candidate_signal.severity,
                            reason=hist_reason,
                        )
                    ],
                }
            )
            self._active_by_fp[rec.fingerprint] = rec
            self._by_id[rec.signal_id] = rec
            self.drop_old_signals()
            return rec, True, False, is_reactivation

        # Update existing active signal
        prev_status = existing.lifecycle_status
        prev_obs = existing.observed_value or observed_value
        if prev_status == SignalLifecycleStatus.ACKNOWLEDGED:
            new_status = SignalLifecycleStatus.ACKNOWLEDGED
            reason = "Updated while acknowledged"
        elif observed_value > prev_obs + 3.0:
            new_status = SignalLifecycleStatus.STRENGTHENING
            reason = f"Observed metric strengthened ({prev_obs:.1f} -> {observed_value:.1f})"
        elif observed_value < prev_obs - 3.0:
            new_status = SignalLifecycleStatus.WEAKENING
            reason = f"Observed metric weakened ({prev_obs:.1f} -> {observed_value:.1f})"
        else:
            new_status = SignalLifecycleStatus.ACTIVE
            reason = "Condition remains active"

        sev_order = list(SignalSeverity)
        is_escalated = sev_order.index(candidate_signal.severity) > sev_order.index(existing.severity)

        new_hist = list(existing.history) + [
            SignalHistoryEntry(
                timestamp=ts,
                previous_status=prev_status,
                new_status=new_status,
                severity=candidate_signal.severity,
                reason=f"{reason}; {severity_reason}",
            )
        ]
        updated = existing.model_copy(
            update={
                "lifecycle_status": new_status,
                "severity": candidate_signal.severity,
                "observed_value": observed_value,
                "previous_value": prev_obs,
                "evidence_confidence": candidate_signal.evidence_confidence,
                "data_coverage": candidate_signal.data_coverage,
                "triggering_metrics": candidate_signal.triggering_metrics,
                "confirmation_summary": candidate_signal.confirmation_summary,
                "context_summary": candidate_signal.context_summary,
                "explanation": candidate_signal.explanation,
                "evaluation_timestamp": ts,
                "last_updated_at": ts,
                "trigger_count": existing.trigger_count + 1,
                "history": new_hist[-MAX_HISTORY_ENTRIES:],
            }
        )
        self._active_by_fp[updated.fingerprint] = updated
        self._by_id[updated.signal_id] = updated
        return updated, False, is_escalated, False

    def acknowledge(self, signal_id: UUID, *, actor: str, note: str | None = None) -> FlowSignalRecord:
        rec = self._by_id.get(signal_id)
        if rec is None:
            raise KeyError(f"Signal {signal_id} not found")
        if rec.lifecycle_status in _TERMINAL_STATES:
            raise ValueError(f"Cannot acknowledge terminal signal in state {rec.lifecycle_status.value}")
        now_ts = datetime.now(timezone.utc)
        updated = rec.model_copy(
            update={
                "lifecycle_status": SignalLifecycleStatus.ACKNOWLEDGED,
                "acknowledged_at": now_ts,
                "acknowledged_by": actor,
                "acknowledgement_note": note,
                "last_updated_at": now_ts,
                "history": list(rec.history)
                + [
                    SignalHistoryEntry(
                        timestamp=now_ts,
                        previous_status=rec.lifecycle_status,
                        new_status=SignalLifecycleStatus.ACKNOWLEDGED,
                        severity=rec.severity,
                        reason=note or "Acknowledged by operator",
                        actor=actor,
                    )
                ],
            }
        )
        self._active_by_fp[updated.fingerprint] = updated
        self._by_id[signal_id] = updated
        return updated

    def resolve(self, signal_id: UUID, *, actor: str, note: str | None = None) -> FlowSignalRecord:
        rec = self._by_id.get(signal_id)
        if rec is None:
            raise KeyError(f"Signal {signal_id} not found")
        now_ts = datetime.now(timezone.utc)
        updated = rec.model_copy(
            update={
                "lifecycle_status": SignalLifecycleStatus.RESOLVED,
                "resolved_at": now_ts,
                "resolved_by": actor,
                "resolution_note": note,
                "last_updated_at": now_ts,
                "history": list(rec.history)
                + [
                    SignalHistoryEntry(
                        timestamp=now_ts,
                        previous_status=rec.lifecycle_status,
                        new_status=SignalLifecycleStatus.RESOLVED,
                        severity=rec.severity,
                        reason=note or "Resolved by operator",
                        actor=actor,
                    )
                ],
            }
        )
        self._active_by_fp[updated.fingerprint] = updated
        self._by_id[signal_id] = updated
        self._resolved_archive.append(updated)
        return updated

    def invalidate_entity(
        self,
        *,
        entity_id: str,
        reason: str,
        now_ts: datetime,
        provider_code: str | None = None,
        timeframe: str | None = None,
    ) -> list[FlowSignalRecord]:
        """Invalidate an entity's open signals, limited to one provider or timeframe if given."""
        ts = now_ts if now_ts.tzinfo else now_ts.replace(tzinfo=timezone.utc)
        invalidated: list[FlowSignalRecord] = []
        for fp, rec in list(self._active_by_fp.items()):
            if provider_code is not None and rec.provider_code != provider_code:
                continue
            if timeframe is not None and rec.timeframe != timeframe:
                continue
            if rec.entity_id == entity_id and rec.lifecycle_status not in _TERMINAL_STATES:
                upd = rec.model_copy(
                    update={
                        "lifecycle_status": SignalLifecycleStatus.INVALIDATED,
                        "last_updated_at": ts,
                        "explanation": f"{rec.explanation} [INVALIDATED: {reason}]",
                        "history": list(rec.history)
                        + [
                            SignalHistoryEntry(
                                timestamp=ts,
                                previous_status=rec.lifecycle_status,
                                new_status=SignalLifecycleStatus.INVALIDATED,
                                severity=rec.severity,
                                reason=reason,
                            )
                        ],
                    }
                )
                self._active_by_fp[fp] = upd
                self._by_id[upd.signal_id] = upd
                invalidated.append(upd)
        return invalidated

    def expire_stale(self, *, now_ts: datetime, expiry_seconds: int) -> list[FlowSignalRecord]:
        ts = now_ts if now_ts.tzinfo else now_ts.replace(tzinfo=timezone.utc)
        expired: list[FlowSignalRecord] = []
        for fp, rec in list(self._active_by_fp.items()):
            if rec.lifecycle_status not in _TERMINAL_STATES:
                if (ts - rec.last_updated_at).total_seconds() >= expiry_seconds:
                    upd = rec.model_copy(
                        update={
                            "lifecycle_status": SignalLifecycleStatus.EXPIRED,
                            "last_updated_at": ts,
                            "history": list(rec.history)
                            + [
                                SignalHistoryEntry(
                                    timestamp=ts,
                                    previous_status=rec.lifecycle_status,
                                    new_status=SignalLifecycleStatus.EXPIRED,
                                    severity=rec.severity,
                                    reason=f"Expired after {expiry_seconds}s without renewal",
                                )
                            ],
                        }
                    )
                    self._active_by_fp[fp] = upd
                    self._by_id[upd.signal_id] = upd
                    expired.append(upd)
        return expired

    def get(self, signal_id: UUID) -> FlowSignalRecord | None:
        return self._by_id.get(signal_id)

    def list_all(self) -> list[FlowSignalRecord]:
        return list(self._by_id.values())

    def list_active(self) -> list[FlowSignalRecord]:
        return [r for r in self._by_id.values() if r.lifecycle_status not in _TERMINAL_STATES]
