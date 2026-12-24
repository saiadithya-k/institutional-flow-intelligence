"""Deterministic signal fingerprinting, duplicate detection, and cooldown control."""

from collections import deque
from datetime import datetime, timezone

from app.market_data.signals.enums import (
    NotificationStatus,
    SignalCategory,
    SignalEntityType,
)
from app.market_data.signals.schemas import AlertDeliveryRecord, FlowSignalRecord


def compute_signal_fingerprint(
    *,
    category: SignalCategory,
    entity_type: SignalEntityType,
    market: str,
    entity_id: str,
    timeframe: str,
    provider_code: str,
) -> str:
    return f"{category.value}:{entity_type.value}:{provider_code.upper()}:{market.upper()}:{entity_id}:{timeframe.lower()}"


class AlertDeduplicationAndCooldown:
    """Tracks notification cooldowns while never suppressing critical invalidations."""

    def __init__(self) -> None:
        self._last_notified_at: dict[str, datetime] = {}
        self.delivery_log: deque[AlertDeliveryRecord] = deque(maxlen=1_000)

    def evaluate_notification(
        self,
        *,
        signal: FlowSignalRecord,
        event_type: str,
        cooldown_seconds: int,
        now_ts: datetime,
        is_critical_invalidation: bool = False,
    ) -> NotificationStatus:
        ts = now_ts if now_ts.tzinfo else now_ts.replace(tzinfo=timezone.utc)
        if is_critical_invalidation:
            status = NotificationStatus.DELIVERED
            reason = "Critical invalidation delivered immediately (never suppressed)."
            self._last_notified_at[signal.fingerprint] = ts
        else:
            last = self._last_notified_at.get(signal.fingerprint)
            if last is not None and (ts - last).total_seconds() < cooldown_seconds:
                status = NotificationStatus.SUPPRESSED_COOLDOWN
                reason = f"Suppressed within {cooldown_seconds}s cooldown window."
            else:
                status = NotificationStatus.DELIVERED
                reason = "Notification delivered."
                self._last_notified_at[signal.fingerprint] = ts

        self.delivery_log.append(
            AlertDeliveryRecord(
                signal_id=signal.signal_id,
                fingerprint=signal.fingerprint,
                event_type=event_type,
                status=status,
                reason=reason,
                recorded_at=ts,
            )
        )
        return status
