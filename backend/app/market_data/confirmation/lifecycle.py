"""Temporal confirmation persistence and lifecycle state machine."""

from datetime import datetime, timezone

from app.market_data.confirmation.enums import (
    ConfirmationCategory,
    ConfirmationLifecycleStatus,
    TimeframeDirection,
)
from app.market_data.confirmation.schemas import (
    ConfirmationConfig,
    ConfirmationLifecycleEntry,
)

# Latest status changes kept. Each result carries a copy, so this also limits what is saved.
MAX_HISTORY_ENTRIES = 100


class ConfirmationLifecycleState:
    """Mutable state record for a single deterministic confirmation_key."""

    def __init__(
        self,
        *,
        first_detected_at: datetime,
        last_updated_at: datetime,
        direction: TimeframeDirection,
        strength: float,
        status: ConfirmationLifecycleStatus,
    ) -> None:
        self.first_detected_at = first_detected_at
        self.last_updated_at = last_updated_at
        self.direction = direction
        self.strength = strength
        self.status = status
        self.consecutive_aligned_evaluations = 1 if direction in (TimeframeDirection.BUY, TimeframeDirection.SELL) else 0
        self.direction_changes = 0
        self.history: list[ConfirmationLifecycleEntry] = []


class ConfirmationLifecycleTracker:
    """Manages deterministic confirmation lifecycle transitions without look-ahead."""

    def __init__(self, config: ConfirmationConfig) -> None:
        self.config = config
        self._states: dict[str, ConfirmationLifecycleState] = {}

    def update(
        self,
        *,
        confirmation_key: str,
        evaluation_cutoff: datetime,
        direction: TimeframeDirection,
        category: ConfirmationCategory,
        overall_strength: float,
        eligible_count: int,
    ) -> tuple[
        ConfirmationLifecycleStatus,
        datetime,
        datetime,
        int,
        int,
        float | None,
        float,
        list[ConfirmationLifecycleEntry],
        bool,
    ]:
        """Advance lifecycle and return (status, first_at, last_at, consec, dir_changes, str_delta, dur_sec, history, transitioned)."""
        now_ts = evaluation_cutoff if evaluation_cutoff.tzinfo else evaluation_cutoff.replace(tzinfo=timezone.utc)
        prev = self._states.get(confirmation_key)

        if category in (ConfirmationCategory.INVALID, ConfirmationCategory.UNSUPPORTED_PROVIDER):
            target = ConfirmationLifecycleStatus.INVALIDATED
            reason = f"Confirmation invalidated ({category.value})"
        elif category == ConfirmationCategory.STALE:
            target = ConfirmationLifecycleStatus.EXPIRED
            reason = "Confirmation expired due to stale timeframe inputs"
        elif category == ConfirmationCategory.MIXED_OR_CONFLICTED:
            target = ConfirmationLifecycleStatus.CONFLICTED
            reason = "Cross-timeframe directional conflict detected"
        elif category in (
            ConfirmationCategory.STRONG_BUY_CONFIRMATION,
            ConfirmationCategory.STRONG_SELL_CONFIRMATION,
            ConfirmationCategory.MODERATE_BUY_CONFIRMATION,
            ConfirmationCategory.MODERATE_SELL_CONFIRMATION,
        ) and eligible_count >= self.config.min_eligible_for_confirmed:
            if prev and prev.status in (
                ConfirmationLifecycleStatus.CONFIRMED,
                ConfirmationLifecycleStatus.STRENGTHENING,
                ConfirmationLifecycleStatus.WEAKENING,
            ) and prev.direction == direction:
                if overall_strength >= prev.strength + 5.0:
                    target = ConfirmationLifecycleStatus.STRENGTHENING
                    reason = "Confirmation strength increased while aligned"
                elif overall_strength <= prev.strength - 5.0:
                    target = ConfirmationLifecycleStatus.WEAKENING
                    reason = "Confirmation strength softened while aligned"
                else:
                    target = ConfirmationLifecycleStatus.CONFIRMED
                    reason = "Sustained multi-timeframe confirmation"
            else:
                target = ConfirmationLifecycleStatus.CONFIRMED
                reason = f"Confirmed across {eligible_count} eligible timeframes"
        elif prev is None:
            target = ConfirmationLifecycleStatus.DETECTED
            reason = "Initial confirmation evaluation recorded"
        else:
            target = ConfirmationLifecycleStatus.DEVELOPING
            reason = "Directional alignment developing"

        if prev is None:
            state = ConfirmationLifecycleState(
                first_detected_at=now_ts,
                last_updated_at=now_ts,
                direction=direction,
                strength=overall_strength,
                status=target,
            )
            entry = ConfirmationLifecycleEntry(
                timestamp=now_ts,
                previous_status=None,
                new_status=target,
                overall_confirmation_strength=overall_strength,
                reason=reason,
            )
            state.history.append(entry)
            self._states[confirmation_key] = state
            return (
                target,
                state.first_detected_at,
                state.last_updated_at,
                state.consecutive_aligned_evaluations,
                state.direction_changes,
                None,
                0.0,
                list(state.history),
                True,
            )

        # Check expiry gap
        if (now_ts - prev.last_updated_at).total_seconds() > self.config.expiry_seconds and target not in (
            ConfirmationLifecycleStatus.INVALIDATED,
            ConfirmationLifecycleStatus.EXPIRED,
        ):
            prev.consecutive_aligned_evaluations = 0

        str_delta = round(overall_strength - prev.strength, 2)
        if prev.direction != direction and direction in (TimeframeDirection.BUY, TimeframeDirection.SELL):
            prev.direction_changes += 1
            prev.consecutive_aligned_evaluations = 1
        elif direction == prev.direction and direction in (TimeframeDirection.BUY, TimeframeDirection.SELL):
            prev.consecutive_aligned_evaluations += 1
        else:
            prev.consecutive_aligned_evaluations = 0

        transitioned = prev.status != target
        prev_status = prev.status
        prev.status = target
        prev.direction = direction
        prev.strength = overall_strength
        prev.last_updated_at = now_ts
        if transitioned:
            prev.history.append(
                ConfirmationLifecycleEntry(
                    timestamp=now_ts,
                    previous_status=prev_status,
                    new_status=target,
                    overall_confirmation_strength=overall_strength,
                    reason=reason,
                )
            )
            del prev.history[:-MAX_HISTORY_ENTRIES]
        dur = max(0.0, (now_ts - prev.first_detected_at).total_seconds())
        return (
            target,
            prev.first_detected_at,
            prev.last_updated_at,
            prev.consecutive_aligned_evaluations,
            prev.direction_changes,
            str_delta,
            dur,
            list(prev.history),
            transitioned,
        )
