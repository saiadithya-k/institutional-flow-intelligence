"""Fail-closed service for M2.3.7 Leaderboards, DB persistence, and Redis events."""

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.events import AgentEvent, EventType
from app.core.bounded import RecentKeys
from app.entitlements.enums import DataAccessScope, DataClassification, DataPurpose
from app.entitlements.policy import DataAccessPolicyService, enforce_shared_pipeline_access
from app.market_data.leaderboards.engine import LeaderboardRankingEngine
from app.market_data.leaderboards.enums import (
    CompanyLeaderboardCategory,
    SectorLeaderboardCategory,
    SnapshotStatus,
)
from app.market_data.leaderboards.models import (
    MarketFlowLeaderboardEntry,
    MarketFlowLeaderboardHistory,
    MarketFlowLeaderboardSnapshot,
    PersonalFlowLeaderboardEntry,
    PersonalFlowLeaderboardSnapshot,
)
from app.market_data.leaderboards.schemas import (
    CompanyRankingCandidate,
    LeaderboardMetrics,
    LeaderboardSnapshot,
    SectorRankingCandidate,
)


class LeaderboardRankingService:
    """Orchestrates entitlement checks, leaderboard generation, DB persistence, and Redis events."""

    def __init__(
        self,
        *,
        policy_service: DataAccessPolicyService | None,
        engine: LeaderboardRankingEngine | None = None,
        session: AsyncSession | None = None,
        redis_client: Any = None,
    ) -> None:
        self.policy_service = policy_service
        self.engine = engine or LeaderboardRankingEngine()
        self.session = session
        self.redis = redis_client
        self._published_keys = RecentKeys()
        self.published_events: int = 0

    async def generate_company_leaderboard(
        self,
        *,
        provider_code: str,
        category: CompanyLeaderboardCategory,
        market: str,
        currency: str,
        timeframe: str,
        candidates: list[CompanyRankingCandidate],
        evaluation_cutoff: datetime,
        top_n: int = 20,
        exchange: str | None = None,
        sector: str | None = None,
        asset_class: str | None = None,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> LeaderboardSnapshot:
        is_personal = (
            data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        snap = self.engine.generate_company_leaderboard(
            category=category,
            market=market,
            currency=currency,
            timeframe=timeframe,
            candidates=candidates,
            evaluation_cutoff=evaluation_cutoff,
            top_n=top_n,
            exchange=exchange,
            sector=sector,
            asset_class=asset_class,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

        if persist and self.session is not None:
            await self._persist_snapshot(snap, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_events(snap, provider_code=provider_code, is_personal=is_personal)
        return snap

    async def generate_sector_leaderboard(
        self,
        *,
        provider_code: str,
        category: SectorLeaderboardCategory,
        market: str,
        currency: str,
        timeframe: str,
        candidates: list[SectorRankingCandidate],
        evaluation_cutoff: datetime,
        top_n: int = 20,
        data_classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
        entitlement_reference: str | None = None,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        persist: bool = True,
        publish_event: bool = True,
    ) -> LeaderboardSnapshot:
        is_personal = (
            data_classification == DataClassification.PERSONAL_RESTRICTED
            or requested_scope == DataAccessScope.PERSONAL
        )
        enforce_shared_pipeline_access(
            self.policy_service,
            provider_code,
            purposes=[DataPurpose.ANALYTICS, DataPurpose.STORAGE],
            target_scope=requested_scope,
            target_is_shared_pipeline=not is_personal,
        )

        snap = self.engine.generate_sector_leaderboard(
            category=category,
            market=market,
            currency=currency,
            timeframe=timeframe,
            candidates=candidates,
            evaluation_cutoff=evaluation_cutoff,
            top_n=top_n,
            data_classification=data_classification,
            entitlement_reference=entitlement_reference,
        )

        if persist and self.session is not None:
            await self._persist_snapshot(snap, is_personal=is_personal)
        if publish_event and self.redis is not None:
            await self._publish_events(snap, provider_code=provider_code, is_personal=is_personal)
        return snap

    async def _persist_snapshot(
        self, snap: LeaderboardSnapshot, *, is_personal: bool, commit: bool = True
    ) -> None:
        assert self.session is not None
        snap_table = PersonalFlowLeaderboardSnapshot if is_personal else MarketFlowLeaderboardSnapshot
        snap_uq = "uq_p_lb_snap_id_cutoff" if is_personal else "uq_lb_snap_id_cutoff"
        entry_table = PersonalFlowLeaderboardEntry if is_personal else MarketFlowLeaderboardEntry

        stmt = (
            pg_insert(snap_table)
            .values(
                id=snap.snapshot_id,
                leaderboard_id=snap.leaderboard_id,
                category=snap.category,
                entity_type=snap.entity_type,
                market=snap.market,
                currency=snap.currency,
                timeframe=snap.timeframe,
                top_n=snap.top_n,
                evaluation_cutoff=snap.evaluation_cutoff,
                status=snap.status.value,
                total_candidates=snap.total_candidates,
                eligible_candidates=snap.eligible_candidates,
                excluded_candidates_count=snap.excluded_candidates_count,
                calculation_version=snap.calculation_version,
                data_classification=snap.data_classification.value,
                entitlement_reference=snap.entitlement_reference,
            )
            .on_conflict_do_update(
                constraint=snap_uq,
                set_={
                    "status": snap.status.value,
                    "total_candidates": snap.total_candidates,
                    "eligible_candidates": snap.eligible_candidates,
                    "excluded_candidates_count": snap.excluded_candidates_count,
                },
            )
        )
        # Another instrument may have saved this cutoff already: keep that row and replace its entries.
        snapshot_id = (await self.session.execute(stmt.returning(snap_table.id))).scalar_one()
        await self.session.execute(delete(entry_table).where(entry_table.snapshot_id == snapshot_id))

        for e in snap.entries:
            self.session.add(
                entry_table(
                    id=uuid4(),
                    snapshot_id=snapshot_id,
                    leaderboard_id=snap.leaderboard_id,
                    entity_id=e.entity_id,
                    entity_type=e.entity_type,
                    provider_code=e.provider_code,
                    market=e.market,
                    currency=e.currency,
                    rank=e.rank,
                    raw_rank=e.raw_rank,
                    previous_rank=e.previous_rank,
                    rank_movement=e.rank_movement,
                    ranking_score=e.ranking_score,
                    evidence_confidence=e.evidence_confidence,
                    data_coverage=e.data_coverage,
                    component_metrics={
                        "buying_strength": e.buying_strength,
                        "selling_strength": e.selling_strength,
                        "activity_intensity": e.activity_intensity,
                        "net_directional_bias": e.net_directional_bias,
                        "confirmation_strength": e.confirmation_strength,
                    },
                    explanation=e.explanation,
                    data_classification=e.data_classification.value,
                )
            )

        self.session.add(
            MarketFlowLeaderboardHistory(
                id=uuid4(),
                snapshot_id=snapshot_id,
                leaderboard_id=snap.leaderboard_id,
                category=snap.category,
                market=snap.market,
                status=snap.status.value,
                eligible_candidates=snap.eligible_candidates,
                data_classification=snap.data_classification.value,
            )
        )
        if commit:
            await self.session.commit()

    async def _publish_events(
        self,
        snap: LeaderboardSnapshot,
        *,
        provider_code: str,
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        main_ev = (
            (
                EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_DEGRADED
                if is_personal
                else EventType.MARKET_FLOW_LEADERBOARD_DEGRADED
            )
            if snap.status != SnapshotStatus.READY
            else (
                EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_UPDATED
                if is_personal
                else EventType.MARKET_FLOW_LEADERBOARD_UPDATED
            )
        )
        await self._emit_single(
            ev_type=main_ev,
            idem_key=f"lb:{main_ev.value}:{snap.leaderboard_id}:{snap.evaluation_cutoff.isoformat()}:{snap.status.value}",
            provider_code=provider_code,
            payload={
                "snapshot_id": str(snap.snapshot_id),
                "leaderboard_id": snap.leaderboard_id,
                "category": snap.category,
                "market": snap.market,
                "evaluation_cutoff": snap.evaluation_cutoff.isoformat(),
                "status": snap.status.value,
                "eligible_candidates": snap.eligible_candidates,
                "calculation_version": snap.calculation_version,
                "data_classification": snap.data_classification.value,
            },
            is_personal=is_personal,
        )

        for eid in snap.entered_entities:
            ev_t = (
                EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED
                if is_personal
                else EventType.MARKET_FLOW_LEADERBOARD_ENTRY_ENTERED
            )
            await self._emit_single(
                ev_type=ev_t,
                idem_key=f"lb:{ev_t.value}:{snap.leaderboard_id}:{eid}:{snap.evaluation_cutoff.isoformat()}",
                provider_code=provider_code,
                payload={
                    "snapshot_id": str(snap.snapshot_id),
                    "category": snap.category,
                    "market": snap.market,
                    "evaluation_cutoff": snap.evaluation_cutoff.isoformat(),
                    "entity_id": eid,
                    "calculation_version": snap.calculation_version,
                },
                is_personal=is_personal,
            )

        for eid in snap.exited_entities:
            ev_t = (
                EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_ENTRY_EXITED
                if is_personal
                else EventType.MARKET_FLOW_LEADERBOARD_ENTRY_EXITED
            )
            await self._emit_single(
                ev_type=ev_t,
                idem_key=f"lb:{ev_t.value}:{snap.leaderboard_id}:{eid}:{snap.evaluation_cutoff.isoformat()}",
                provider_code=provider_code,
                payload={
                    "snapshot_id": str(snap.snapshot_id),
                    "category": snap.category,
                    "market": snap.market,
                    "evaluation_cutoff": snap.evaluation_cutoff.isoformat(),
                    "entity_id": eid,
                    "calculation_version": snap.calculation_version,
                },
                is_personal=is_personal,
            )

        for e in snap.entries:
            if not e.stabilized and e.rank_movement not in (None, 0):
                ev_t = (
                    EventType.PERSONAL_MARKET_FLOW_LEADERBOARD_RANK_CHANGED
                    if is_personal
                    else EventType.MARKET_FLOW_LEADERBOARD_RANK_CHANGED
                )
                await self._emit_single(
                    ev_type=ev_t,
                    idem_key=f"lb:{ev_t.value}:{snap.leaderboard_id}:{e.entity_id}:{snap.evaluation_cutoff.isoformat()}",
                    provider_code=provider_code,
                    payload={
                        "snapshot_id": str(snap.snapshot_id),
                        "category": snap.category,
                        "market": snap.market,
                        "evaluation_cutoff": snap.evaluation_cutoff.isoformat(),
                        "entity_id": e.entity_id,
                        "rank": e.rank,
                        "previous_rank": e.previous_rank,
                        "rank_movement": e.rank_movement,
                        "calculation_version": snap.calculation_version,
                    },
                    is_personal=is_personal,
                )

    async def _emit_single(
        self,
        *,
        ev_type: EventType,
        idem_key: str,
        provider_code: str,
        payload: dict[str, Any],
        is_personal: bool,
    ) -> None:
        assert self.redis is not None
        if idem_key in self._published_keys:
            return
        event = AgentEvent(
            event_type=ev_type,
            schema_version="1.0.0",
            source_agent_id=provider_code,
            idempotency_key=idem_key,
            payload=payload,
        )
        if is_personal and not event.stream_name.startswith("ifi:personal:"):
            raise ValueError("Refusing to publish personal leaderboard event to shared stream.")
        await self.redis.xadd(
            event.stream_name,
            event.to_stream_fields(),
            maxlen=10_000,
            approximate=True,
        )
        self._published_keys.add(idem_key)
        self.published_events += 1
        self.engine.metrics.published_events = self.published_events

    def metrics(self) -> LeaderboardMetrics:
        m = self.engine.metrics.model_copy(deep=True)
        m.published_events = self.published_events
        return m
