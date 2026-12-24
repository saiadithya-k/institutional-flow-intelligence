"""FRED macroeconomic series and observation ingestion service."""

import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.config import BackoffConfig
from app.agent_framework.events import AgentEvent, EventType
from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.agent_framework.types import AgentRole
from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_derived_output_access,
    enforce_shared_pipeline_access,
)
from app.entitlements.schemas import DerivedOutputLineage
from app.macro.models import MacroSyncRun
from app.macro.repository import MacroRepository
from app.macro.validators import normalize_series_id
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.providers.fred.constants import FRED_PROVIDER_CODE
from app.market_data.providers.fred.provider import FredProvider

logger = logging.getLogger(__name__)


class MacroEventPublisher:
    """Publishes versioned macro AgentEvent envelopes to Redis Streams (never includes API key)."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        max_retries: int = 3,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.redis = redis_client
        self.audit_logger = audit_logger or StructuredAuditLogger()
        self.policy_service = policy_service
        self.backoff = ExponentialBackoffPolicy(
            BackoffConfig(
                initial_delay_seconds=0.1,
                max_delay_seconds=2.0,
                multiplier=2.0,
                max_retries=max_retries,
            )
        )
        self.published_count = 0
        self.failed_count = 0
        self.last_error: str | None = None

    async def publish(
        self,
        *,
        event_type: EventType,
        correlation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> str | None:
        enforce_shared_pipeline_access(
            self.policy_service,
            FRED_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        derived_sources = payload.get("derived_sources")
        if isinstance(derived_sources, list):
            enforce_derived_output_access(
                self.policy_service,
                DerivedOutputLineage(source_providers=derived_sources),
                requested_scope=DataAccessScope.TEAM,
                purpose=DataPurpose.ANALYTICS,
            )
        if self.redis is None:
            self.failed_count += 1
            self.last_error = "Redis client is not configured."
            return None

        event = AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            correlation_id=correlation_id,
            source_agent_id=FRED_PROVIDER_CODE,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        fields = event.to_stream_fields()
        attempt = 0
        while True:
            attempt += 1
            try:
                entry_id = await self.redis.xadd(
                    event.stream_name, fields, maxlen=10_000, approximate=True
                )
                self.published_count += 1
                return str(entry_id)
            except Exception as exc:
                self.last_error = str(exc)
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue
                self.failed_count += 1
                await self.audit_logger.record(
                    AuditRecord(
                        agent_id=FRED_PROVIDER_CODE,
                        agent_role=AgentRole.MARKET_DATA,
                        action="macro.redis.publish.failed",
                        outcome="dropped",
                        correlation_id=correlation_id,
                        metadata={"event_type": event_type.value, "error": str(exc)},
                    )
                )
                return None


class MacroIngestionService:
    """Idempotent ingestion for FRED series metadata and observations."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: FredProvider,
        settings: Settings,
        event_publisher: MacroEventPublisher | None = None,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.repo = MacroRepository(session)
        self.event_publisher = event_publisher
        self.audit_logger = audit_logger or StructuredAuditLogger()
        self.policy_service = policy_service

    async def sync_series(
        self,
        *,
        series_ids: list[str] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        incremental: bool = True,
    ) -> MacroSyncRun:
        """Synchronize series metadata and observations for one or more FRED series."""
        enforce_shared_pipeline_access(
            self.policy_service,
            FRED_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        targets = [
            normalize_series_id(s)
            for s in (series_ids or self.settings.FRED_INITIAL_SERIES)
            if s.strip()
        ]
        if not targets:
            raise ValueError("At least one FRED series_id is required.")

        end_d = end_date or datetime.now(timezone.utc).date()
        default_start = start_date or (
            end_d - timedelta(days=365 * self.settings.FRED_INITIAL_HISTORY_YEARS)
        )
        if default_start > end_d:
            raise ValueError("start_date must be <= end_date.")

        correlation_id = str(uuid4())
        run = MacroSyncRun(
            provider_code=FRED_PROVIDER_CODE,
            series_id=targets[0] if len(targets) == 1 else None,
            series_ids=targets,
            start_date=default_start,
            end_date=end_d,
            started_at=datetime.now(timezone.utc),
            status=DiscoveryRunStatus.RUNNING.value,
            metadata_json={"incremental": incremental},
        )
        self.session.add(run)
        await self.session.flush()

        if self.event_publisher:
            await self.event_publisher.publish(
                event_type=EventType.MACRO_SYNC_STARTED,
                correlation_id=correlation_id,
                payload={"run_id": run.id, "series_ids": targets},
            )

        errors: list[str] = []
        batch_limit = self.settings.FRED_OBSERVATION_BATCH_SIZE

        for sid in targets:
            try:
                meta = await self.provider.get_series_metadata(sid)
                await self.repo.upsert_series(meta)
                await self.session.flush()

                if self.event_publisher:
                    await self.event_publisher.publish(
                        event_type=EventType.MACRO_SERIES_DISCOVERED,
                        correlation_id=correlation_id,
                        idempotency_key=f"macro:series:{sid}:{meta.last_updated}",
                        payload={
                            "provider_code": FRED_PROVIDER_CODE,
                            "series_id": sid,
                            "units": meta.units,
                            "frequency": meta.frequency,
                        },
                    )

                obs_start = default_start
                if incremental:
                    latest_d = await self.repo.get_latest_observation_date(sid)
                    if latest_d is not None and latest_d > obs_start:
                        # Re-check recent window to catch revisions
                        obs_start = max(default_start, latest_d - timedelta(days=30))

                offset = 0
                while True:
                    page = await self.provider.get_observations(
                        series_id=sid,
                        observation_start=obs_start,
                        observation_end=end_d,
                        limit=batch_limit,
                        offset=offset,
                    )
                    if not page.observations:
                        break

                    for obs in page.observations:
                        run.records_received += 1
                        try:
                            async with self.session.begin_nested():
                                outcome = await self.repo.upsert_observation(
                                    obs,
                                    units=meta.units,
                                    frequency=meta.frequency,
                                    transformation="lin",
                                    provider_code=FRED_PROVIDER_CODE,
                                )
                            if outcome == "inserted":
                                run.records_inserted += 1
                            elif outcome == "revised":
                                run.records_updated += 1

                            if self.event_publisher and outcome in ("inserted", "revised"):
                                evt_type = (
                                    EventType.MACRO_OBSERVATION_REVISED
                                    if outcome == "revised"
                                    else EventType.MACRO_OBSERVATION_RECEIVED
                                )
                                await self.event_publisher.publish(
                                    event_type=evt_type,
                                    correlation_id=correlation_id,
                                    idempotency_key=(
                                        f"macro:obs:{sid}:{obs.observation_date.isoformat()}:"
                                        f"{obs.realtime_start.isoformat()}:{outcome}"
                                    ),
                                    payload={
                                        "provider_code": FRED_PROVIDER_CODE,
                                        "series_id": sid,
                                        "observation_date": obs.observation_date.isoformat(),
                                        "value": str(obs.value) if obs.value is not None else None,
                                        "is_missing": obs.is_missing,
                                        "units": meta.units,
                                        "frequency": meta.frequency,
                                        "realtime_start": obs.realtime_start.isoformat(),
                                        "realtime_end": obs.realtime_end.isoformat(),
                                        "ingestion_timestamp": datetime.now(timezone.utc).isoformat(),
                                    },
                                )
                        except Exception as obs_exc:
                            run.records_rejected += 1
                            errors.append(f"{sid}@{obs.observation_date}: {obs_exc}")

                    if len(page.observations) < batch_limit or (offset + len(page.observations)) >= page.count:
                        break
                    offset += batch_limit

                await self.session.commit()
            except Exception as series_exc:
                errors.append(f"{sid}: {series_exc}")
                logger.warning("FRED sync failed for series %s: %s", sid, series_exc)
                await self.session.rollback()

        if errors and (run.records_inserted + run.records_updated) > 0:
            run.status = DiscoveryRunStatus.PARTIAL_FAILURE.value
        elif errors and (run.records_inserted + run.records_updated) == 0:
            run.status = DiscoveryRunStatus.FAILED.value
        else:
            run.status = DiscoveryRunStatus.COMPLETED.value

        run.completed_at = datetime.now(timezone.utc)
        if errors:
            run.error_summary = "; ".join(errors[:20])

        self.session.add(run)
        await self.session.commit()
        await self.session.refresh(run)

        if self.event_publisher:
            await self.event_publisher.publish(
                event_type=(
                    EventType.MACRO_SYNC_FAILED
                    if run.status == DiscoveryRunStatus.FAILED.value
                    else EventType.MACRO_SYNC_COMPLETED
                ),
                correlation_id=correlation_id,
                payload={
                    "run_id": run.id,
                    "status": run.status,
                    "records_received": run.records_received,
                    "records_inserted": run.records_inserted,
                    "records_updated": run.records_updated,
                    "records_rejected": run.records_rejected,
                },
            )

        await self.audit_logger.record(
            AuditRecord(
                agent_id=FRED_PROVIDER_CODE,
                agent_role=AgentRole.MARKET_DATA,
                action="macro.sync.run",
                outcome=run.status,
                correlation_id=correlation_id,
                metadata={
                    "run_id": run.id,
                    "series_count": len(targets),
                    "inserted": run.records_inserted,
                    "revised": run.records_updated,
                    "rejected": run.records_rejected,
                },
            )
        )
        return run

