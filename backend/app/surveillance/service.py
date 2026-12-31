"""Unified service facade for Institutional Activity Surveillance & In-App Alerts."""

from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent_framework.events import AgentEvent, EventType
from app.core.config import Settings
from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessPolicyService
from app.events_backbone.schemas import StandardEventEnvelope
from app.events_backbone.service import EventBackboneService
from app.market_data.confirmation.service import MultiTimeframeConfirmationService
from app.market_data.flow_scoring.service import FlowStrengthScoringService
from app.market_data.institutional.service import InstitutionalActivityService
from app.security.dependencies import _LOCAL_OWNER_UUID
from app.surveillance.coordinator import SurveillanceCoordinator
from app.surveillance.enums import (
    AlertLifecycleState,
    AlertSeverity,
    FeedEventKind,
    PolicyCategory,
    ProvenanceKind,
    SurveillanceDirection,
    SurveillanceHealthStatus,
)
from app.surveillance.lifecycle import OPEN_ALERT_STATES, AlertLifecycleManager
from app.surveillance.models import (
    SurveillanceAlert,
    SurveillanceAlertHistory,
    SurveillanceAlertPolicy,
    SurveillancePreference,
    SurveillanceStockState,
    SurveillanceWatchlist,
    SurveillanceWatchlistItem,
)
from app.surveillance.policy_engine import AlertPolicyEngine
from app.surveillance.schemas import (
    AlertHistoryEntrySchema,
    AlertPolicySchema,
    AlertPolicyUpdateRequest,
    AlertStatsSchema,
    DetectorContributionItem,
    EvidenceDetail,
    ProvenancePayload,
    StockInvestigationSchema,
    SurveillanceAlertSchema,
    SurveillanceFeedItemSchema,
    SurveillanceIncidentSchema,
    SurveillancePreferenceSchema,
    SurveillancePreferenceUpdateRequest,
    SurveillanceStatusSchema,
    SurveillanceStockStateSchema,
    TimeframeConfirmationItem,
    WatchlistCreateRequest,
    WatchlistItemCreateRequest,
    WatchlistItemSchema,
    WatchlistSchema,
)
from app.surveillance.universe_monitor import UniverseMonitor
from app.surveillance.validator import SignalValidationEngine
from app.surveillance.watchlist_monitor import PriorityWatchlistMonitor
from app.surveillance.ws import SurveillanceWebSocketHub

logger = logging.getLogger(__name__)

_STATE_RANK = {
    s: i
    for i, s in enumerate(
        (
            AlertLifecycleState.DISMISSED,
            AlertLifecycleState.RESOLVED,
            AlertLifecycleState.DETECTED,
            AlertLifecycleState.VALIDATING,
            AlertLifecycleState.CONFIRMED,
            AlertLifecycleState.ACTIVE,
        )
    )
}
_SEVERITY_RANK = {s: i for i, s in enumerate(AlertSeverity)}


class InstitutionalSurveillanceService:
    """High-level service coordinating persistence, surveillance cycles, RBAC, and WS delivery."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        policy_service: DataAccessPolicyService | None = None,
        institutional_service: InstitutionalActivityService | None = None,
        flow_strength_service: FlowStrengthScoringService | None = None,
        confirmation_service: MultiTimeframeConfirmationService | None = None,
        event_backbone: EventBackboneService | None = None,
        ws_hub: SurveillanceWebSocketHub | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.policy_service = policy_service
        self.event_backbone = event_backbone
        self.ws_hub = ws_hub or SurveillanceWebSocketHub()

        self.universe = UniverseMonitor(
            institutional_service=institutional_service,
            flow_strength_service=flow_strength_service,
            confirmation_service=confirmation_service,
        )
        self.watchlists = PriorityWatchlistMonitor()
        self.validator = SignalValidationEngine(
            policy_service=policy_service,
            institutional_service=institutional_service,
            flow_strength_service=flow_strength_service,
            confirmation_service=confirmation_service,
        )
        self.policy_engine = AlertPolicyEngine()
        self.lifecycle = AlertLifecycleManager()
        self.coordinator = SurveillanceCoordinator(
            universe_monitor=self.universe,
            watchlist_monitor=self.watchlists,
            validator=self.validator,
            policy_engine=self.policy_engine,
            lifecycle_manager=self.lifecycle,
        )

        self._preferences: dict[UUID, SurveillancePreferenceSchema] = {}
        self._feed: dict[UUID, list[SurveillanceFeedItemSchema]] = {}
        self._active_owners: set[UUID] = {_LOCAL_OWNER_UUID}
        self._policies_loaded_for: set[str] = set()

    # ------------------------------------------------------------------
    # Preferences & Policies
    # ------------------------------------------------------------------
    async def get_preferences(
        self,
        *,
        owner_user_id: UUID,
        session: AsyncSession | None = None,
    ) -> SurveillancePreferenceSchema:
        self._active_owners.add(owner_user_id)
        if owner_user_id in self._preferences:
            return self._preferences[owner_user_id]
        if session is not None:
            row = await session.scalar(
                select(SurveillancePreference).where(SurveillancePreference.owner_user_id == owner_user_id)
            )
            if row is not None:
                pref = SurveillancePreferenceSchema(
                    owner_user_id=row.owner_user_id,
                    alerts_enabled=row.alerts_enabled,
                    buy_alerts_enabled=row.buy_alerts_enabled,
                    sell_alerts_enabled=row.sell_alerts_enabled,
                    min_activity_score=row.min_activity_score,
                    min_evidence_confidence=row.min_evidence_confidence,
                    min_persistence_windows=row.min_persistence_windows,
                    min_timeframes=row.min_timeframes,
                    cooldown_seconds=row.cooldown_seconds,
                    watchlist_priority_boost=row.watchlist_priority_boost,
                    watchlist_only_alerts=row.watchlist_only_alerts,
                    muted_symbols=list(row.muted_symbols or []),
                    updated_at=row.updated_at,
                )
                self._preferences[owner_user_id] = pref
                return pref

        pref = SurveillancePreferenceSchema(owner_user_id=owner_user_id)
        if session is None:
            return pref  # Not cached: saved settings may exist that could not be read here.
        self._preferences[owner_user_id] = pref
        await self._upsert_preference(pref, session=session)
        return pref

    async def update_preferences(
        self,
        *,
        owner_user_id: UUID,
        req: SurveillancePreferenceUpdateRequest,
        session: AsyncSession | None = None,
    ) -> SurveillancePreferenceSchema:
        current = await self.get_preferences(owner_user_id=owner_user_id, session=session)
        updates = req.model_dump(exclude_none=True)
        if "muted_symbols" in updates:
            updates["muted_symbols"] = sorted({s.strip().upper() for s in updates["muted_symbols"] if s.strip()})
        updates["updated_at"] = datetime.now(timezone.utc)
        updated = current.model_copy(update=updates)
        self._preferences[owner_user_id] = updated
        # The same data must be judged again under the new settings.
        self.universe.forget_evaluations(str(owner_user_id))
        if session is not None:
            await self._upsert_preference(updated, session=session)
        return updated

    async def _upsert_preference(self, pref: SurveillancePreferenceSchema, *, session: AsyncSession) -> None:
        stmt = (
            pg_insert(SurveillancePreference)
            .values(
                owner_user_id=pref.owner_user_id,
                alerts_enabled=pref.alerts_enabled,
                buy_alerts_enabled=pref.buy_alerts_enabled,
                sell_alerts_enabled=pref.sell_alerts_enabled,
                min_activity_score=pref.min_activity_score,
                min_evidence_confidence=pref.min_evidence_confidence,
                min_persistence_windows=pref.min_persistence_windows,
                min_timeframes=pref.min_timeframes,
                cooldown_seconds=pref.cooldown_seconds,
                watchlist_priority_boost=pref.watchlist_priority_boost,
                watchlist_only_alerts=pref.watchlist_only_alerts,
                muted_symbols=pref.muted_symbols,
                updated_at=pref.updated_at,
            )
            .on_conflict_do_update(
                constraint="uq_surveillance_preferences_owner_user_id",
                set_={
                    "alerts_enabled": pref.alerts_enabled,
                    "buy_alerts_enabled": pref.buy_alerts_enabled,
                    "sell_alerts_enabled": pref.sell_alerts_enabled,
                    "min_activity_score": pref.min_activity_score,
                    "min_evidence_confidence": pref.min_evidence_confidence,
                    "min_persistence_windows": pref.min_persistence_windows,
                    "min_timeframes": pref.min_timeframes,
                    "cooldown_seconds": pref.cooldown_seconds,
                    "watchlist_priority_boost": pref.watchlist_priority_boost,
                    "watchlist_only_alerts": pref.watchlist_only_alerts,
                    "muted_symbols": pref.muted_symbols,
                    "updated_at": pref.updated_at,
                },
            )
        )
        await session.execute(stmt)

    def list_policies(self, *, owner_user_id: UUID) -> list[AlertPolicySchema]:
        return self.policy_engine.list_policies(owner_user_id=owner_user_id)

    async def load_policies(self, *, owner_user_id: UUID, session: AsyncSession) -> None:
        """Load saved alert rules once per user, so changes survive a restart."""
        keys = [k for k in ("SYSTEM", str(owner_user_id)) if k not in self._policies_loaded_for]
        if not keys:
            return
        rows = await session.scalars(
            select(SurveillanceAlertPolicy).where(SurveillanceAlertPolicy.owner_scope_key.in_(keys))
        )
        for r in rows:
            self.policy_engine.load_saved(
                AlertPolicySchema(
                    id=r.id,
                    name=r.name,
                    category=PolicyCategory(r.category),
                    policy_version=r.policy_version,
                    enabled=r.enabled,
                    min_activity_score=r.min_activity_score,
                    min_evidence_confidence=r.min_evidence_confidence,
                    min_detectors=r.min_detectors,
                    min_timeframes=r.min_timeframes,
                    persistence_windows=r.persistence_windows,
                    cooldown_seconds=r.cooldown_seconds,
                    watchlist_only=r.watchlist_only,
                    severity=AlertSeverity(r.severity),
                    owner_user_id=r.owner_user_id,
                )
            )
        self._policies_loaded_for.update(keys)

    async def update_policy(
        self,
        *,
        policy_id: UUID,
        owner_user_id: UUID,
        req: AlertPolicyUpdateRequest,
        is_admin: bool = False,
        session: AsyncSession | None = None,
    ) -> AlertPolicySchema:
        updated = self.policy_engine.update_policy(
            policy_id=policy_id,
            owner_user_id=owner_user_id,
            req=req,
            is_admin=is_admin,
        )
        if updated is None:
            raise IFIException(status_code=404, error_code="POLICY_NOT_FOUND", message="Alert policy not found.")
        if session is not None:
            scope_key = str(updated.owner_user_id) if updated.owner_user_id else "SYSTEM"
            now = datetime.now(timezone.utc)
            stmt = (
                pg_insert(SurveillanceAlertPolicy)
                .values(
                    id=updated.id,
                    owner_scope_key=scope_key,
                    owner_user_id=updated.owner_user_id,
                    name=updated.name,
                    category=updated.category.value,
                    policy_version=updated.policy_version,
                    enabled=updated.enabled,
                    min_activity_score=updated.min_activity_score,
                    min_evidence_confidence=updated.min_evidence_confidence,
                    min_detectors=updated.min_detectors,
                    min_timeframes=updated.min_timeframes,
                    persistence_windows=updated.persistence_windows,
                    cooldown_seconds=updated.cooldown_seconds,
                    watchlist_only=updated.watchlist_only,
                    severity=updated.severity.value,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_update(
                    constraint="uq_surv_policy_scope_cat",
                    set_={
                        "enabled": updated.enabled,
                        "min_activity_score": updated.min_activity_score,
                        "min_evidence_confidence": updated.min_evidence_confidence,
                        "min_detectors": updated.min_detectors,
                        "min_timeframes": updated.min_timeframes,
                        "persistence_windows": updated.persistence_windows,
                        "cooldown_seconds": updated.cooldown_seconds,
                        "watchlist_only": updated.watchlist_only,
                        "severity": updated.severity.value,
                        "updated_at": now,
                    },
                )
            )
            await session.execute(stmt)
        return updated

    # ------------------------------------------------------------------
    # Watchlists CRUD
    # ------------------------------------------------------------------
    async def list_watchlists(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> list[WatchlistSchema]:
        self._active_owners.add(owner_user_id)
        if session is not None:
            await self._hydrate_watchlists_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        states_map = {st.instrument_key: st for st in self.universe.list_states(str(owner_user_id))}
        wls = self.watchlists.list_watchlists(
            owner_user_id=owner_user_id,
            allow_all=allow_all,
            states_by_instrument=states_map,
        )
        if session is not None:
            for wl in wls:
                await self._upsert_watchlist(wl, session=session)
        return wls

    async def create_watchlist(
        self,
        *,
        owner_user_id: UUID,
        req: WatchlistCreateRequest,
        is_admin: bool = False,
        session: AsyncSession | None = None,
    ) -> WatchlistSchema:
        self._active_owners.add(owner_user_id)
        wl = self.watchlists.create_watchlist(owner_user_id=owner_user_id, req=req, is_admin=is_admin)
        if session is not None:
            await self._upsert_watchlist(wl, session=session)
        return wl

    async def add_watchlist_item(
        self,
        *,
        watchlist_id: UUID,
        owner_user_id: UUID,
        req: WatchlistItemCreateRequest,
        is_admin: bool = False,
        session: AsyncSession | None = None,
    ) -> WatchlistItemSchema:
        self._active_owners.add(owner_user_id)
        if session is not None:
            await self._hydrate_watchlists_from_db(owner_user_id=owner_user_id, allow_all=is_admin, session=session)
        item, _ = self.watchlists.add_item(
            watchlist_id=watchlist_id,
            owner_user_id=owner_user_id,
            req=req,
            is_admin=is_admin,
        )
        if session is not None:
            stmt = (
                pg_insert(SurveillanceWatchlistItem)
                .values(
                    id=item.id,
                    watchlist_id=item.watchlist_id,
                    owner_user_id=owner_user_id,
                    instrument_key=item.instrument_key,
                    symbol=item.symbol,
                    exchange=item.exchange,
                    market=item.market,
                    priority_level=item.priority_level,
                    notes=item.notes,
                    created_at=item.created_at,
                )
                .on_conflict_do_update(
                    constraint="uq_surv_wl_item_inst",
                    set_={"priority_level": item.priority_level, "notes": item.notes},
                )
            )
            await session.execute(stmt)
        return item

    async def remove_watchlist_item(
        self,
        *,
        watchlist_id: UUID,
        item_id: UUID,
        owner_user_id: UUID,
        is_admin: bool = False,
        session: AsyncSession | None = None,
    ) -> WatchlistItemSchema:
        if session is not None:
            await self._hydrate_watchlists_from_db(owner_user_id=owner_user_id, allow_all=is_admin, session=session)
        removed = self.watchlists.remove_item(
            watchlist_id=watchlist_id,
            item_id=item_id,
            owner_user_id=owner_user_id,
            is_admin=is_admin,
        )
        if session is not None:
            row = await session.get(SurveillanceWatchlistItem, removed.id)
            if row is not None:
                await session.delete(row)
        # Keep existing universe state intact, only update priority marker cleanly
        st = self.universe.get_state(str(owner_user_id), removed.instrument_key)
        if st is not None:
            remaining_keys = self.watchlists.get_priority_instrument_keys(owner_user_id=owner_user_id)
            st.watchlist_priority = removed.instrument_key in remaining_keys
        return removed

    async def _hydrate_watchlists_from_db(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool,
        session: AsyncSession,
    ) -> None:
        q = select(SurveillanceWatchlist)
        if not allow_all:
            q = q.where(
                (SurveillanceWatchlist.owner_user_id == owner_user_id)
                | (SurveillanceWatchlist.access_scope == DataAccessScope.TEAM.value)
            )
        rows = (await session.scalars(q)).all()
        for wl_row in rows:
            if wl_row.id in self.watchlists._watchlists:
                continue
            item_rows = (
                await session.scalars(
                    select(SurveillanceWatchlistItem).where(SurveillanceWatchlistItem.watchlist_id == wl_row.id)
                )
            ).all()
            items = [
                WatchlistItemSchema(
                    id=ir.id,
                    watchlist_id=ir.watchlist_id,
                    instrument_key=ir.instrument_key,
                    symbol=ir.symbol,
                    exchange=ir.exchange,
                    market=ir.market,
                    priority_level=ir.priority_level,
                    notes=ir.notes,
                    created_at=ir.created_at,
                )
                for ir in item_rows
            ]
            self.watchlists._watchlists[wl_row.id] = WatchlistSchema(
                id=wl_row.id,
                owner_user_id=wl_row.owner_user_id,
                name=wl_row.name,
                description=wl_row.description,
                access_scope=DataAccessScope(wl_row.access_scope),
                is_default=wl_row.is_default,
                items=items,
                created_at=wl_row.created_at,
                updated_at=wl_row.updated_at,
            )

    async def _upsert_watchlist(self, wl: WatchlistSchema, *, session: AsyncSession) -> None:
        stmt = (
            pg_insert(SurveillanceWatchlist)
            .values(
                id=wl.id,
                owner_user_id=wl.owner_user_id,
                name=wl.name,
                description=wl.description,
                access_scope=wl.access_scope.value,
                is_default=wl.is_default,
                created_at=wl.created_at,
                updated_at=wl.updated_at,
            )
            .on_conflict_do_update(
                constraint="uq_surv_wl_owner_name",
                set_={"description": wl.description, "updated_at": wl.updated_at},
            )
        )
        await session.execute(stmt)

    # ------------------------------------------------------------------
    # Surveillance Cycle Execution & Persistence
    # ------------------------------------------------------------------
    async def run_cycle(
        self,
        *,
        owner_user_id: UUID,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        session: AsyncSession | None = None,
        publish_events: bool = True,
    ) -> dict[str, Any]:
        self._active_owners.add(owner_user_id)
        if session is not None:
            await self._hydrate_watchlists_from_db(owner_user_id=owner_user_id, allow_all=False, session=session)
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=False, session=session)

            await self.load_policies(owner_user_id=owner_user_id, session=session)

        prefs = await self.get_preferences(owner_user_id=owner_user_id, session=session)
        alerts_changed, feed_events = await self.coordinator.run_cycle_for_user(
            owner_user_id=owner_user_id,
            prefs=prefs,
            requested_scope=requested_scope,
        )

        if feed_events:
            owner_feed = self._feed.setdefault(owner_user_id, [])
            owner_feed[:0] = sorted(feed_events, key=lambda x: x.timestamp, reverse=True)
            del owner_feed[200:]

        if session is not None:
            for st in self.universe.list_states(str(owner_user_id)):
                await self._upsert_stock_state(owner_user_id, requested_scope, st, session=session)
            for alert in alerts_changed:
                history = self.lifecycle.get_history(
                    alert_id=alert.alert_id,
                    owner_user_id=owner_user_id,
                    allow_all=True,
                )
                await self._persist_alert(alert, history, session=session)

        for alert in alerts_changed:
            await self.ws_hub.broadcast_to_user(
                owner_user_id=owner_user_id,
                event_type="SURVEILLANCE_ALERT_UPDATED",
                payload=alert.model_dump(mode="json"),
            )
        for fe in feed_events:
            await self.ws_hub.broadcast_to_user(
                owner_user_id=owner_user_id,
                event_type="SURVEILLANCE_FEED_EVENT",
                payload=fe.model_dump(mode="json"),
            )

        if publish_events and self.event_backbone is not None:
            await self._publish_backbone_events(owner_user_id=owner_user_id, alerts=alerts_changed)

        return {"alerts_changed": alerts_changed, "feed_events": feed_events}

    async def run_scheduled_surveillance_pass(self) -> int:
        """Check every user's watchlist and save the results. One user's failure does not stop the others."""
        if self.session_factory is None:
            total = 0
            for uid in list(self._active_owners):
                total += len((await self.run_cycle(owner_user_id=uid))["alerts_changed"])
            return total
        async with self.session_factory() as session:
            owners = set(await session.scalars(select(SurveillanceWatchlistItem.owner_user_id).distinct()))
            shared = await session.scalar(
                select(SurveillanceWatchlistItem.id)
                .join(SurveillanceWatchlist, SurveillanceWatchlistItem.watchlist_id == SurveillanceWatchlist.id)
                .where(SurveillanceWatchlist.access_scope == DataAccessScope.TEAM.value)
                .limit(1)
            )
        if shared is not None:
            owners |= self._active_owners  # A shared list also belongs to users without a list of their own.
        else:
            # A user who just removed their last stock may still have open alerts to close.
            owners |= {a.owner_user_id for a in self.lifecycle.open_alerts()}
        total = 0
        for uid in owners:
            try:
                async with self.session_factory() as session:
                    res = await self.run_cycle(owner_user_id=uid, session=session)
                    await session.commit()
                total += len(res["alerts_changed"])
            except Exception:
                logger.exception("Surveillance pass failed for one user; the others continue")
        return total

    async def _publish_backbone_events(self, *, owner_user_id: UUID, alerts: list[SurveillanceAlertSchema]) -> None:
        if self.event_backbone is None:
            return
        for alert in alerts:
            is_personal = alert.data_classification == DataClassification.PERSONAL_RESTRICTED
            if alert.lifecycle_state == AlertLifecycleState.RESOLVED:
                ev_type = (
                    EventType.PERSONAL_SURVEILLANCE_ALERT_RESOLVED
                    if is_personal
                    else EventType.SURVEILLANCE_ALERT_RESOLVED
                )
            else:
                ev_type = (
                    EventType.PERSONAL_SURVEILLANCE_ALERT_GENERATED
                    if is_personal
                    else EventType.SURVEILLANCE_ALERT_GENERATED
                )
            agent_ev = AgentEvent(
                event_type=ev_type,
                source_agent_id="ifi-institutional-surveillance-agent",
                idempotency_key=f"surv:{alert.alert_id}:{alert.lifecycle_state.value}:{alert.last_updated_at.isoformat()}",
                payload={
                    "alert_id": str(alert.alert_id),
                    "owner_user_id": str(owner_user_id),
                    "instrument_key": alert.instrument_key,
                    "direction": alert.direction.value,
                    "lifecycle_state": alert.lifecycle_state.value,
                },
            )
            env = StandardEventEnvelope(
                event_id=agent_ev.event_id,
                event_type=ev_type.value,
                producer="institutional_surveillance_agent",
                provider_code=alert.data_provenance.provider_code,
                market=alert.market,
                data_classification=alert.data_classification,
                access_scope=DataAccessScope.PERSONAL if is_personal else DataAccessScope.TEAM,
                idempotency_key=agent_ev.resolved_idempotency_key(),
                payload=agent_ev.payload,
            )
            try:
                await self.event_backbone.publish(stream_name=agent_ev.stream_name, envelope=env)
            except Exception as exc:
                logger.warning("Failed to publish surveillance event to EventBackbone: %s", exc)

    # ------------------------------------------------------------------
    # Query & Alert Lifecycle Actions
    # ------------------------------------------------------------------
    async def get_status(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceStatusSchema:
        if self.coordinator.cycles_completed == 0:
            await self.run_cycle(owner_user_id=owner_user_id, session=session, publish_events=False)
        elif session is not None:
            await self._hydrate_watchlists_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        states = self.universe.list_states(str(owner_user_id))
        alerts = await self.list_alerts(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        wl_keys = self.watchlists.get_priority_instrument_keys(owner_user_id=owner_user_id)

        buy_active = sum(
            1 for a in alerts if a.lifecycle_state in (AlertLifecycleState.ACTIVE, AlertLifecycleState.CONFIRMED) and a.direction == SurveillanceDirection.BUY
        )
        sell_active = sum(
            1 for a in alerts if a.lifecycle_state in (AlertLifecycleState.ACTIVE, AlertLifecycleState.CONFIRMED) and a.direction == SurveillanceDirection.SELL
        )
        validating = sum(
            1 for a in alerts if a.lifecycle_state in (AlertLifecycleState.DETECTED, AlertLifecycleState.VALIDATING)
        )
        resolved = sum(1 for a in alerts if a.lifecycle_state == AlertLifecycleState.RESOLVED)
        unread = sum(1 for a in alerts if not a.is_read)

        unavailable_count = sum(1 for s in states if s.provenance_kind == ProvenanceKind.UNAVAILABLE)
        health = (
            SurveillanceHealthStatus.DEGRADED
            if self.coordinator.last_error
            else (
                SurveillanceHealthStatus.PARTIAL_COVERAGE
                if states and unavailable_count > 0
                else (SurveillanceHealthStatus.HEALTHY if states else SurveillanceHealthStatus.IDLE)
            )
        )
        notes: list[str] = []
        if not states:
            notes.append("Your watchlist is empty. Add stocks to start surveillance.")
        if unavailable_count > 0:
            notes.append(f"{unavailable_count} watchlist {'stock has' if unavailable_count == 1 else 'stocks have'} no trade data right now.")

        live_trading = bool(getattr(self.settings, "ENABLE_LIVE_TRADING", False))
        return SurveillanceStatusSchema(
            health_status=health,
            monitored_instruments=len(states),
            priority_watchlist_instruments=len(wl_keys),
            active_buying_alerts=buy_active,
            active_selling_alerts=sell_active,
            validating_alerts=validating,
            resolved_alerts=resolved,
            unread_alerts=unread,
            cycles_completed=self.coordinator.cycles_completed,
            last_processed_at=self.coordinator.last_processed_at,
            live_trading_enabled=live_trading,
            coverage_notes=notes,
        )

    async def list_universe(
        self,
        *,
        owner_user_id: UUID,
        market: str | None = None,
        exchange: str | None = None,
        direction: SurveillanceDirection | None = None,
        watchlist_only: bool = False,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
        session: AsyncSession | None = None,
    ) -> dict[str, Any]:
        if not self.universe.list_states(str(owner_user_id)):
            await self.run_cycle(owner_user_id=owner_user_id, session=session, publish_events=False)
        items = self.universe.list_states(str(owner_user_id))
        if market:
            items = [i for i in items if i.market == market.strip().upper()]
        if exchange:
            items = [i for i in items if i.exchange == exchange.strip().upper()]
        if direction:
            items = [i for i in items if i.direction == direction]
        if watchlist_only:
            items = [i for i in items if i.watchlist_priority]
        if search:
            q = search.strip().upper()
            items = [i for i in items if q in i.symbol.upper() or q in i.instrument_key.upper()]
        total = len(items)
        offset = (page - 1) * page_size
        return {
            "items": [i.model_dump(mode="json") for i in items[offset : offset + page_size]],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def get_feed(
        self,
        *,
        owner_user_id: UUID,
        kind: FeedEventKind | None = None,
        watchlist_only: bool = False,
        limit: int = 50,
        session: AsyncSession | None = None,
    ) -> list[SurveillanceFeedItemSchema]:
        if owner_user_id not in self._feed:
            await self.run_cycle(owner_user_id=owner_user_id, session=session, publish_events=False)
        items = list(self._feed.get(owner_user_id, []))
        # Also materialize any active/resolved alerts not yet represented in feed
        known_ids = {f.alert_id for f in items if f.alert_id is not None}
        for alert in self.lifecycle.list_alerts(owner_user_id=owner_user_id):
            if alert.alert_id not in known_ids:
                items.append(self.coordinator._feed_from_alert(alert))
        items.sort(key=lambda f: f.timestamp, reverse=True)
        if kind:
            items = [i for i in items if i.kind == kind]
        if watchlist_only:
            items = [i for i in items if i.watchlist_priority]
        return items[:limit]

    async def get_stock_investigation(
        self,
        *,
        instrument_key: str,
        owner_user_id: UUID,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        session: AsyncSession | None = None,
    ) -> StockInvestigationSchema:
        await self.run_cycle(owner_user_id=owner_user_id, requested_scope=requested_scope, session=session, publish_events=False)
        st = self.universe.get_state(str(owner_user_id), instrument_key)
        if st is None:
            sig = self.validator.validate_instrument(
                instrument_key=instrument_key,
                requested_scope=requested_scope,
                watchlist_priority=instrument_key in self.watchlists.get_priority_instrument_keys(owner_user_id=owner_user_id),
            )
            st = self.universe.build_state(sig)  # A one-time look; the stock is not put under surveillance.

        alerts = [
            a
            for a in await self.list_alerts(owner_user_id=owner_user_id, session=session)
            if a.instrument_key == instrument_key
        ]
        # The newest lifecycle entries of every alert about this stock.
        history: list[AlertHistoryEntrySchema] = []
        for a in alerts:
            history.extend(
                self.lifecycle.get_history(alert_id=a.alert_id, owner_user_id=owner_user_id)
            )
        history.sort(key=lambda h: h.recorded_at, reverse=True)
        memberships = self.watchlists.get_memberships_for_instrument(
            owner_user_id=owner_user_id,
            instrument_key=instrument_key,
        )
        return StockInvestigationSchema(
            stock=st,
            alerts=alerts,
            alert_history=history,
            watchlist_memberships=memberships,
        )

    async def list_alerts(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool = False,
        state: AlertLifecycleState | None = None,
        direction: SurveillanceDirection | None = None,
        unread_only: bool = False,
        watchlist_only: bool = False,
        category: PolicyCategory | None = None,
        severity: AlertSeverity | None = None,
        symbol: str | None = None,
        session: AsyncSession | None = None,
    ) -> list[SurveillanceAlertSchema]:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        items = self.lifecycle.list_alerts(owner_user_id=owner_user_id, allow_all=allow_all)
        if state:
            items = [i for i in items if i.lifecycle_state == state]
        if direction:
            items = [i for i in items if i.direction == direction]
        if unread_only:
            items = [i for i in items if not i.is_read]
        if watchlist_only:
            items = [i for i in items if i.watchlist_priority]
        if category:
            items = [i for i in items if i.category == category]
        if severity:
            items = [i for i in items if i.severity == severity]
        if symbol:
            q = symbol.strip().upper()
            items = [i for i in items if q in i.symbol.upper()]
        return items

    async def list_incidents(
        self,
        *,
        owner_user_id: UUID,
        open_only: bool = True,
        limit: int = 100,
        session: AsyncSession | None = None,
    ) -> list[SurveillanceIncidentSchema]:
        """Group alerts by stock and direction, so one event is not shown as several alerts."""
        groups: dict[tuple[str, SurveillanceDirection, bool], list[SurveillanceAlertSchema]] = {}
        for a in await self.list_alerts(owner_user_id=owner_user_id, session=session):
            is_open = a.lifecycle_state in OPEN_ALERT_STATES
            if open_only and not is_open:
                continue
            groups.setdefault((a.instrument_key, a.direction, is_open), []).append(a)
        out = []
        for (key, direction, is_open), alerts in groups.items():
            lead = max(
                alerts,
                key=lambda a: (_STATE_RANK[a.lifecycle_state], _SEVERITY_RANK[a.severity], a.last_updated_at),
            )
            out.append(
                SurveillanceIncidentSchema(
                    incident_key=f"{key}:{direction.value}:{'open' if is_open else 'closed'}",
                    instrument_key=key,
                    symbol=lead.symbol,
                    exchange=lead.exchange,
                    market=lead.market,
                    direction=direction,
                    lifecycle_state=lead.lifecycle_state,
                    severity=max((a.severity for a in alerts), key=lambda s: _SEVERITY_RANK[s]),
                    headline_category=lead.category,
                    categories=sorted({a.category for a in alerts}, key=lambda c: c.value),
                    alert_ids=[a.alert_id for a in alerts],
                    unread_count=sum(1 for a in alerts if not a.is_read),
                    activity_score=lead.activity_score,
                    evidence_confidence=lead.evidence_confidence,
                    provenance_kind=lead.provenance_kind,
                    evidence=lead.evidence,
                    first_detected_at=min(a.first_detected_at for a in alerts),
                    last_updated_at=max(a.last_updated_at for a in alerts),
                )
            )
        out.sort(key=lambda i: (_STATE_RANK[i.lifecycle_state], i.activity_score), reverse=True)
        return out[:limit]

    async def get_alert_stats(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> AlertStatsSchema:
        items = await self.list_alerts(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        return AlertStatsSchema(
            total=len(items),
            unread=sum(1 for a in items if not a.is_read),
            detected=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.DETECTED),
            validating=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.VALIDATING),
            confirmed=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.CONFIRMED),
            active=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.ACTIVE),
            resolved=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.RESOLVED),
            dismissed=sum(1 for a in items if a.lifecycle_state == AlertLifecycleState.DISMISSED),
            buy_active=sum(1 for a in items if a.lifecycle_state in OPEN_ALERT_STATES and a.direction == SurveillanceDirection.BUY),
            sell_active=sum(1 for a in items if a.lifecycle_state in OPEN_ALERT_STATES and a.direction == SurveillanceDirection.SELL),
            watchlist_active=sum(1 for a in items if a.lifecycle_state in OPEN_ALERT_STATES and a.watchlist_priority),
        )

    async def get_alert(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceAlertSchema:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        return self.lifecycle.get_alert(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)

    async def get_alert_history(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> list[AlertHistoryEntrySchema]:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        return self.lifecycle.get_history(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)

    async def mark_read(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceAlertSchema:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        alert = self.lifecycle.mark_read(alert_id=alert_id, owner_user_id=owner_user_id, allow_all=allow_all)
        if session is not None:
            await self._persist_alert(alert, [], session=session)
        await self.ws_hub.broadcast_to_user(
            owner_user_id=alert.owner_user_id,
            event_type="SURVEILLANCE_ALERT_UPDATED",
            payload=alert.model_dump(mode="json"),
        )
        return alert

    async def acknowledge_alert(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        actor: str,
        note: str | None = None,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceAlertSchema:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        alert, entry = self.lifecycle.acknowledge(
            alert_id=alert_id,
            owner_user_id=owner_user_id,
            actor=actor,
            note=note,
            allow_all=allow_all,
        )
        if session is not None:
            await self._persist_alert(alert, [entry], session=session)
        await self.ws_hub.broadcast_to_user(
            owner_user_id=alert.owner_user_id,
            event_type="SURVEILLANCE_ALERT_UPDATED",
            payload=alert.model_dump(mode="json"),
        )
        return alert

    async def dismiss_alert(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        actor: str,
        note: str | None = None,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceAlertSchema:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        alert, entry = self.lifecycle.transition(
            alert_id=alert_id,
            owner_user_id=owner_user_id,
            target_state=AlertLifecycleState.DISMISSED,
            actor=actor,
            reason=note or "Dismissed by operator.",
            allow_all=allow_all,
        )
        if session is not None:
            await self._persist_alert(alert, [entry], session=session)
        await self.ws_hub.broadcast_to_user(
            owner_user_id=alert.owner_user_id,
            event_type="SURVEILLANCE_ALERT_UPDATED",
            payload=alert.model_dump(mode="json"),
        )
        return alert

    async def resolve_alert(
        self,
        *,
        alert_id: UUID,
        owner_user_id: UUID,
        actor: str,
        note: str | None = None,
        allow_all: bool = False,
        session: AsyncSession | None = None,
    ) -> SurveillanceAlertSchema:
        if session is not None:
            await self._hydrate_alerts_from_db(owner_user_id=owner_user_id, allow_all=allow_all, session=session)
        alert, entry = self.lifecycle.transition(
            alert_id=alert_id,
            owner_user_id=owner_user_id,
            target_state=AlertLifecycleState.RESOLVED,
            actor=actor,
            reason=note or "Resolved manually by operator.",
            allow_all=allow_all,
        )
        if session is not None:
            await self._persist_alert(alert, [entry], session=session)
        await self.ws_hub.broadcast_to_user(
            owner_user_id=alert.owner_user_id,
            event_type="SURVEILLANCE_ALERT_UPDATED",
            payload=alert.model_dump(mode="json"),
        )
        return alert

    # ------------------------------------------------------------------
    # DB Persistence Helpers
    # ------------------------------------------------------------------
    async def _upsert_stock_state(
        self,
        owner_user_id: UUID,
        scope: DataAccessScope,
        st: SurveillanceStockStateSchema,
        *,
        session: AsyncSession,
    ) -> None:
        now = datetime.now(timezone.utc)
        stmt = (
            pg_insert(SurveillanceStockState)
            .values(
                owner_scope_key=str(owner_user_id),
                owner_user_id=owner_user_id,
                access_scope=scope.value,
                data_classification=st.data_provenance.data_classification.value,
                instrument_key=st.instrument_key,
                symbol=st.symbol,
                exchange=st.exchange,
                market=st.market,
                provider_code=st.provider_code,
                direction=st.direction.value,
                buying_score=st.buying_score,
                selling_score=st.selling_score,
                activity_intensity=st.activity_intensity,
                evidence_confidence=st.evidence_confidence,
                persistence_windows=st.persistence_windows,
                watchlist_priority=st.watchlist_priority,
                coverage_status=st.coverage_status,
                provenance_kind=st.provenance_kind.value,
                detector_contributions=[d.model_dump(mode="json") for d in st.detector_contributions],
                timeframe_confirmations=[t.model_dump(mode="json") for t in st.timeframe_confirmations],
                data_provenance=st.data_provenance.model_dump(mode="json"),
                evidence_detail=st.evidence.model_dump(mode="json"),
                last_evaluated_at=st.last_evaluated_at,
                updated_at=now,
            )
            .on_conflict_do_update(
                constraint="uq_surv_stock_scope_inst",
                set_={
                    "direction": st.direction.value,
                    "buying_score": st.buying_score,
                    "selling_score": st.selling_score,
                    "activity_intensity": st.activity_intensity,
                    "evidence_confidence": st.evidence_confidence,
                    "persistence_windows": st.persistence_windows,
                    "watchlist_priority": st.watchlist_priority,
                    "coverage_status": st.coverage_status,
                    "provenance_kind": st.provenance_kind.value,
                    "detector_contributions": [d.model_dump(mode="json") for d in st.detector_contributions],
                    "timeframe_confirmations": [t.model_dump(mode="json") for t in st.timeframe_confirmations],
                    "data_provenance": st.data_provenance.model_dump(mode="json"),
                    "evidence_detail": st.evidence.model_dump(mode="json"),
                    "last_evaluated_at": st.last_evaluated_at,
                    "updated_at": now,
                },
            )
        )
        await session.execute(stmt)

    async def _persist_alert(
        self,
        alert: SurveillanceAlertSchema,
        new_history: list[AlertHistoryEntrySchema],
        *,
        session: AsyncSession,
    ) -> None:
        stmt = (
            pg_insert(SurveillanceAlert)
            .values(
                id=alert.alert_id,
                owner_user_id=alert.owner_user_id,
                access_scope=alert.access_scope.value,
                data_classification=alert.data_classification.value,
                fingerprint=alert.fingerprint,
                symbol=alert.symbol,
                exchange=alert.exchange,
                market=alert.market,
                instrument_key=alert.instrument_key,
                direction=alert.direction.value,
                category=alert.category.value,
                severity=alert.severity.value,
                lifecycle_state=alert.lifecycle_state.value,
                activity_score=alert.activity_score,
                buying_score=alert.buying_score,
                selling_score=alert.selling_score,
                evidence_confidence=alert.evidence_confidence,
                activity_intensity=alert.activity_intensity,
                watchlist_priority=alert.watchlist_priority,
                triggering_detector=alert.triggering_detector,
                policy_id=alert.policy_id,
                policy_version=alert.policy_version,
                activation_reason=alert.activation_reason,
                resolution_reason=alert.resolution_reason,
                detector_contributions=[d.model_dump(mode="json") for d in alert.detector_contributions],
                timeframe_confirmations=[t.model_dump(mode="json") for t in alert.timeframe_confirmations],
                data_provenance=alert.data_provenance.model_dump(mode="json"),
                evidence_detail=alert.evidence.model_dump(mode="json"),
                provenance_kind=alert.provenance_kind.value,
                is_read=alert.is_read,
                acknowledged_at=alert.acknowledged_at,
                acknowledged_by=alert.acknowledged_by,
                resolved_at=alert.resolved_at,
                dismissed_at=alert.dismissed_at,
                first_detected_at=alert.first_detected_at,
                last_updated_at=alert.last_updated_at,
                cooldown_until=alert.cooldown_until,
            )
            .on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "lifecycle_state": alert.lifecycle_state.value,
                    "activity_score": alert.activity_score,
                    "buying_score": alert.buying_score,
                    "selling_score": alert.selling_score,
                    "evidence_confidence": alert.evidence_confidence,
                    "activity_intensity": alert.activity_intensity,
                    "watchlist_priority": alert.watchlist_priority,
                    "resolution_reason": alert.resolution_reason,
                    "detector_contributions": [d.model_dump(mode="json") for d in alert.detector_contributions],
                    "timeframe_confirmations": [t.model_dump(mode="json") for t in alert.timeframe_confirmations],
                    "data_provenance": alert.data_provenance.model_dump(mode="json"),
                    "evidence_detail": alert.evidence.model_dump(mode="json"),
                    "provenance_kind": alert.provenance_kind.value,
                    "is_read": alert.is_read,
                    "acknowledged_at": alert.acknowledged_at,
                    "acknowledged_by": alert.acknowledged_by,
                    "resolved_at": alert.resolved_at,
                    "dismissed_at": alert.dismissed_at,
                    "last_updated_at": alert.last_updated_at,
                    "cooldown_until": alert.cooldown_until,
                },
            )
        )
        await session.execute(stmt)
        for entry in new_history:
            hist_stmt = (
                pg_insert(SurveillanceAlertHistory)
                .values(
                    id=entry.history_id,
                    alert_id=entry.alert_id,
                    owner_user_id=alert.owner_user_id,
                    previous_state=entry.previous_state.value if entry.previous_state else None,
                    new_state=entry.new_state.value,
                    triggering_detector=entry.triggering_detector,
                    policy_version=entry.policy_version,
                    reason=entry.reason,
                    actor=entry.actor,
                    evidence_snapshot=entry.evidence_snapshot,
                    recorded_at=entry.recorded_at,
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )
            await session.execute(hist_stmt)

    async def _hydrate_alerts_from_db(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool,
        session: AsyncSession,
    ) -> None:
        q = select(SurveillanceAlert).order_by(desc(SurveillanceAlert.last_updated_at)).limit(250)
        if not allow_all:
            q = q.where(SurveillanceAlert.owner_user_id == owner_user_id)
        rows = (await session.scalars(q)).all()
        for row in rows:
            if row.id in self.lifecycle._alerts:
                continue
            alert = SurveillanceAlertSchema(
                alert_id=row.id,
                owner_user_id=row.owner_user_id,
                access_scope=DataAccessScope(row.access_scope),
                data_classification=DataClassification(row.data_classification),
                fingerprint=row.fingerprint,
                symbol=row.symbol,
                exchange=row.exchange,
                market=row.market,
                instrument_key=row.instrument_key,
                direction=SurveillanceDirection(row.direction),
                category=PolicyCategory(row.category),
                severity=AlertSeverity(row.severity),
                lifecycle_state=AlertLifecycleState(row.lifecycle_state),
                activity_score=row.activity_score,
                buying_score=row.buying_score,
                selling_score=row.selling_score,
                evidence_confidence=row.evidence_confidence,
                activity_intensity=row.activity_intensity,
                watchlist_priority=row.watchlist_priority,
                triggering_detector=row.triggering_detector,
                policy_id=row.policy_id,
                policy_version=row.policy_version,
                activation_reason=row.activation_reason,
                resolution_reason=row.resolution_reason,
                detector_contributions=[DetectorContributionItem(**d) for d in (row.detector_contributions or [])],
                timeframe_confirmations=[TimeframeConfirmationItem(**t) for t in (row.timeframe_confirmations or [])],
                data_provenance=ProvenancePayload(**(row.data_provenance or {})),
                evidence=EvidenceDetail(**(row.evidence_detail or {})),
                provenance_kind=ProvenanceKind(row.provenance_kind),
                is_read=row.is_read,
                acknowledged_at=row.acknowledged_at,
                acknowledged_by=row.acknowledged_by,
                resolved_at=row.resolved_at,
                dismissed_at=row.dismissed_at,
                first_detected_at=row.first_detected_at,
                last_updated_at=row.last_updated_at,
                cooldown_until=row.cooldown_until,
            )
            self.lifecycle._alerts[alert.alert_id] = alert
            if alert.cooldown_until is not None:
                key = (alert.owner_user_id, alert.fingerprint)
                if alert.cooldown_until > self.lifecycle._cooldowns.get(key, alert.first_detected_at):
                    self.lifecycle._cooldowns[key] = alert.cooldown_until
            hist_rows = (
                await session.scalars(
                    select(SurveillanceAlertHistory)
                    .where(SurveillanceAlertHistory.alert_id == row.id)
                    .order_by(SurveillanceAlertHistory.recorded_at)
                )
            ).all()
            self.lifecycle._history[alert.alert_id] = [
                AlertHistoryEntrySchema(
                    history_id=h.id,
                    alert_id=h.alert_id,
                    previous_state=AlertLifecycleState(h.previous_state) if h.previous_state else None,
                    new_state=AlertLifecycleState(h.new_state),
                    triggering_detector=h.triggering_detector,
                    policy_version=h.policy_version,
                    reason=h.reason,
                    actor=h.actor,
                    evidence_snapshot=h.evidence_snapshot or {},
                    recorded_at=h.recorded_at,
                )
                for h in hist_rows
            ]
