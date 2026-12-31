"""SurveillanceCoordinator scheduling idempotent, bounded-concurrency surveillance cycles."""

import asyncio
from datetime import datetime, timezone
import logging
from uuid import UUID

from app.entitlements.enums import DataAccessScope
from app.surveillance.enums import (
    AlertLifecycleState,
    FeedEventKind,
    PolicyCategory,
    ProvenanceKind,
    SurveillanceDirection,
)
from app.surveillance.lifecycle import OPEN_ALERT_STATES, AlertLifecycleManager
from app.surveillance.policy_engine import AlertPolicyEngine
from app.surveillance.schemas import (
    SurveillanceAlertSchema,
    SurveillanceFeedItemSchema,
    SurveillancePreferenceSchema,
    ValidatedStockSignal,
)
from app.surveillance.universe_monitor import UniverseMonitor
from app.surveillance.validator import SignalValidationEngine
from app.surveillance.watchlist_monitor import PriorityWatchlistMonitor

logger = logging.getLogger(__name__)


class SurveillanceCoordinator:
    """Coordinates market universe scans, priority watchlists, validation, and alerts."""

    def __init__(
        self,
        *,
        universe_monitor: UniverseMonitor,
        watchlist_monitor: PriorityWatchlistMonitor,
        validator: SignalValidationEngine,
        policy_engine: AlertPolicyEngine,
        lifecycle_manager: AlertLifecycleManager,
        max_concurrency: int = 8,
    ) -> None:
        self.universe = universe_monitor
        self.watchlists = watchlist_monitor
        self.validator = validator
        self.policy_engine = policy_engine
        self.lifecycle = lifecycle_manager
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self.cycles_completed: int = 0
        self.last_processed_at: datetime | None = None
        self.last_error: str | None = None

    async def run_cycle_for_user(
        self,
        *,
        owner_user_id: UUID,
        prefs: SurveillancePreferenceSchema,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        max_instruments: int = 1000,
    ) -> tuple[list[SurveillanceAlertSchema], list[SurveillanceFeedItemSchema]]:
        """Execute an idempotent bounded-concurrency surveillance cycle for a single user scope."""
        now = datetime.now(timezone.utc)
        owner_scope_key = str(owner_user_id)
        watchlist_keys = self.watchlists.get_priority_instrument_keys(owner_user_id=owner_user_id)
        alerts_changed: list[SurveillanceAlertSchema] = []
        feed_events: list[SurveillanceFeedItemSchema] = []
        gone = self.universe.forget_unwatched(owner_scope_key, watchlist_keys)
        open_unwatched = {
            a.instrument_key
            for a in self.lifecycle.list_alerts(owner_user_id=owner_user_id)
            if a.lifecycle_state in OPEN_ALERT_STATES and a.instrument_key not in watchlist_keys
        }
        for alert in self.lifecycle.resolve_unwatched(
            owner_user_id=owner_user_id, instrument_keys=[*gone, *open_unwatched], now=now
        ):
            alerts_changed.append(alert)
            feed_events.append(self._resolved_event(alert, now))
        ordered_keys = self.universe.discover_eligible_instruments(
            scope=requested_scope,
            watchlist_keys=watchlist_keys,
        )[:max_instruments]

        async def _eval_one(inst_key: str) -> tuple[ValidatedStockSignal | None, str]:
            async with self._semaphore:
                prev_state = self.universe.get_state(owner_scope_key, inst_key)
                prev_score = self.universe.get_previous_score(owner_scope_key, inst_key)
                prev_persist = prev_state.persistence_windows if prev_state else 0
                sig = self.validator.validate_instrument(
                    instrument_key=inst_key,
                    requested_scope=requested_scope,
                    watchlist_priority=inst_key in watchlist_keys,
                    previous_activity_score=prev_score,
                    previous_persistence=prev_persist,
                    previous_as_of=prev_state.data_provenance.source_watermark if prev_state else None,
                    previous_direction=prev_state.direction if prev_state else None,
                    now_ts=now,
                )
                return sig, inst_key

        results = await asyncio.gather(*(_eval_one(k) for k in ordered_keys), return_exceptions=True)
        self.last_error = None

        for item in results:
            if isinstance(item, Exception):
                logger.warning("Instrument surveillance validation error: %s", item)
                self.last_error = str(item)
                continue
            signal, _ = item
            if signal is None:
                continue

            if not self.universe.is_duplicate_evaluation(owner_scope_key, signal):
                matches = self.policy_engine.evaluate(signal=signal, prefs=prefs)
                for match in matches:
                    if match.policy.category == PolicyCategory.WATCHLIST_STOCK_ACTIVITY and self._has_specific_alert(
                        owner_user_id, signal
                    ):
                        continue
                    alert, _, newly_active = self.lifecycle.process_match(
                        owner_user_id=owner_user_id,
                        signal=signal,
                        match=match,
                        cooldown_override_seconds=prefs.cooldown_seconds,
                        now_ts=now,
                    )
                    if alert is not None:
                        alerts_changed.append(alert)
                        if newly_active:
                            feed_events.append(self._feed_from_alert(alert))

                resolved_pairs = self.lifecycle.auto_resolve_decayed(
                    owner_user_id=owner_user_id,
                    signal=signal,
                    now_ts=now,
                )
                for res_alert, _ in resolved_pairs:
                    alerts_changed.append(res_alert)
                    feed_events.append(self._resolved_event(res_alert, now))

            active_count = sum(
                1
                for a in self.lifecycle.list_alerts(owner_user_id=owner_user_id)
                if a.instrument_key == signal.instrument_key
                and a.lifecycle_state in OPEN_ALERT_STATES
            )
            self.universe.record_state(owner_scope_key, signal, active_alert_count=active_count)

        self.cycles_completed += 1
        self.last_processed_at = now
        return alerts_changed, feed_events

    def _has_specific_alert(self, owner_user_id: UUID, signal: ValidatedStockSignal) -> bool:
        return any(
            a.instrument_key == signal.instrument_key
            and a.direction == signal.direction
            and a.category != PolicyCategory.WATCHLIST_STOCK_ACTIVITY
            and a.lifecycle_state in OPEN_ALERT_STATES
            for a in self.lifecycle.list_alerts(owner_user_id=owner_user_id)
        )

    @staticmethod
    def _resolved_event(alert: SurveillanceAlertSchema, now: datetime) -> SurveillanceFeedItemSchema:
        return SurveillanceFeedItemSchema(
            event_id=f"res:{alert.alert_id}:{now.timestamp()}",
            timestamp=now,
            kind=FeedEventKind.RESOLVED_ACTIVITY,
            symbol=alert.symbol,
            exchange=alert.exchange,
            instrument_key=alert.instrument_key,
            direction=alert.direction,
            headline=f"{alert.symbol} ({alert.exchange}) activity resolved",
            summary=alert.resolution_reason or "Flow activity subsided.",
            activity_score=alert.activity_score,
            evidence_confidence=alert.evidence_confidence,
            watchlist_priority=alert.watchlist_priority,
            provenance_kind=alert.provenance_kind,
            alert_id=alert.alert_id,
            lifecycle_state=AlertLifecycleState.RESOLVED,
        )

    @staticmethod
    def _feed_from_alert(alert: SurveillanceAlertSchema) -> SurveillanceFeedItemSchema:
        if alert.watchlist_priority and alert.category == PolicyCategory.WATCHLIST_STOCK_ACTIVITY:
            kind = FeedEventKind.WATCHLIST_ACTIVITY
        elif alert.category == PolicyCategory.MULTI_TIMEFRAME_CONFIRMATION:
            kind = FeedEventKind.MTF_CONFIRMATION
        elif alert.category in (
            PolicyCategory.PERSISTENT_BUYING_ACTIVITY,
            PolicyCategory.PERSISTENT_SELLING_ACTIVITY,
        ):
            kind = FeedEventKind.PERSISTENT_SIGNAL
        elif alert.category == PolicyCategory.INCREASING_FLOW_STRENGTH:
            kind = FeedEventKind.INCREASING_ACTIVITY
        elif alert.lifecycle_state == AlertLifecycleState.RESOLVED:
            kind = FeedEventKind.RESOLVED_ACTIVITY
        elif alert.direction == SurveillanceDirection.SELL:
            kind = FeedEventKind.NEW_SELLING
        else:
            kind = FeedEventKind.NEW_BUYING

        prov_tag = " [Delayed]" if alert.provenance_kind == ProvenanceKind.DELAYED else ""
        return SurveillanceFeedItemSchema(
            event_id=f"alert:{alert.alert_id}:{alert.last_updated_at.timestamp()}",
            timestamp=alert.last_updated_at,
            kind=kind,
            symbol=alert.symbol,
            exchange=alert.exchange,
            instrument_key=alert.instrument_key,
            direction=alert.direction,
            headline=f"{alert.symbol} ({alert.exchange}) — {alert.category.value.replace('_', ' ').title()}{prov_tag}",
            summary=alert.activation_reason,
            activity_score=alert.activity_score,
            evidence_confidence=alert.evidence_confidence,
            watchlist_priority=alert.watchlist_priority,
            provenance_kind=alert.provenance_kind,
            alert_id=alert.alert_id,
            lifecycle_state=alert.lifecycle_state,
        )
