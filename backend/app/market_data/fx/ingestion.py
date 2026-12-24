"""Frankfurter FX historical & currency catalogue ingestion service."""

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
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.fx.models import FxSyncRun
from app.market_data.fx.repository import FxRepository
from app.market_data.providers.frankfurter.constants import (
    FRANKFURTER_PROVIDER_CODE,
    resolve_source_mode,
)
from app.market_data.providers.frankfurter.provider import FrankfurterProvider
from app.market_data.providers.frankfurter.validators import normalize_currency_code

logger = logging.getLogger(__name__)


class FxEventPublisher:
    """Publishes versioned FX AgentEvent envelopes to Redis Streams with bounded retry."""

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
            FRANKFURTER_PROVIDER_CODE,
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
            source_agent_id=FRANKFURTER_PROVIDER_CODE,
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
                        agent_id=FRANKFURTER_PROVIDER_CODE,
                        agent_role=AgentRole.MARKET_DATA,
                        action="fx.redis.publish.failed",
                        outcome="dropped",
                        correlation_id=correlation_id,
                        metadata={"event_type": event_type.value, "error": str(exc)},
                    )
                )
                return None


class FxIngestionService:
    """Idempotent chunked ingestion for Frankfurter currency catalogue & reference rates."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        provider: FrankfurterProvider,
        settings: Settings,
        event_publisher: FxEventPublisher | None = None,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.settings = settings
        self.repo = FxRepository(session)
        self.event_publisher = event_publisher
        self.audit_logger = audit_logger or StructuredAuditLogger()
        self.policy_service = policy_service

    async def refresh_currencies(self) -> int:
        """Fetch and idempotently upsert the Frankfurter currency catalogue."""
        enforce_shared_pipeline_access(
            self.policy_service,
            FRANKFURTER_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        items = await self.provider.get_currencies()
        count = await self.repo.upsert_currencies(items)
        await self.session.commit()
        return count

    async def sync_historical_rates(
        self,
        *,
        base_currency: str | None = None,
        quote_currencies: list[str] | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        source_provider: str | None = None,
        expand_providers: bool = False,
    ) -> FxSyncRun:
        """Synchronize daily FX reference rates in bounded date chunks."""
        enforce_shared_pipeline_access(
            self.policy_service,
            FRANKFURTER_PROVIDER_CODE,
            purposes=[DataPurpose.INGESTION, DataPurpose.STORAGE],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        base = normalize_currency_code(
            base_currency or self.settings.FRANKFURTER_INITIAL_BASE_CURRENCY
        )
        quotes = [
            normalize_currency_code(q)
            for q in (quote_currencies or self.settings.FRANKFURTER_INITIAL_QUOTE_CURRENCIES)
            if normalize_currency_code(q) != base
        ]
        if not quotes:
            raise ValueError("At least one quote currency distinct from base is required.")

        end_d = to_date or datetime.now(timezone.utc).date()
        start_d = from_date or (
            end_d - timedelta(days=self.settings.FRANKFURTER_INITIAL_HISTORY_DAYS)
        )
        if start_d > end_d:
            raise ValueError("from_date must be <= to_date.")

        mode, norm_source_provider = resolve_source_mode(source_provider)
        correlation_id = str(uuid4())

        run = FxSyncRun(
            provider_code=FRANKFURTER_PROVIDER_CODE,
            source_mode=mode.value,
            source_provider=norm_source_provider,
            base_currency=base,
            quote_currencies=quotes,
            from_date=start_d,
            to_date=end_d,
            started_at=datetime.now(timezone.utc),
            status=DiscoveryRunStatus.RUNNING.value,
            metadata_json={
                "expand_providers": expand_providers,
                "chunk_days": self.settings.FRANKFURTER_SYNC_BATCH_SIZE,
            },
        )
        self.session.add(run)
        await self.session.flush()

        if self.event_publisher:
            await self.event_publisher.publish(
                event_type=EventType.FX_SYNC_STARTED,
                correlation_id=correlation_id,
                payload={
                    "run_id": run.id,
                    "base_currency": base,
                    "quote_currencies": quotes,
                    "source_mode": mode.value,
                    "from_date": start_d.isoformat(),
                    "to_date": end_d.isoformat(),
                },
            )

        errors: list[str] = []
        chunk_days = self.settings.FRANKFURTER_SYNC_BATCH_SIZE
        chunk_start = start_d

        while chunk_start <= end_d:
            chunk_end = min(chunk_start + timedelta(days=chunk_days - 1), end_d)
            try:
                observations = await self.provider.get_historical_rates(
                    base=base,
                    quotes=quotes,
                    from_date=chunk_start,
                    to_date=chunk_end,
                    source_provider=norm_source_provider,
                    expand_providers=expand_providers,
                )
                for obs in observations:
                    run.rates_fetched += 1
                    try:
                        async with self.session.begin_nested():
                            outcome = await self.repo.upsert_rate(obs)
                        if outcome == "inserted":
                            run.rates_inserted += 1
                        elif outcome == "updated":
                            run.rates_updated += 1

                        if self.event_publisher:
                            await self.event_publisher.publish(
                                event_type=EventType.FX_RATE_VALIDATED,
                                correlation_id=correlation_id,
                                idempotency_key=(
                                    f"fx:{obs.base_currency}:{obs.quote_currency}:"
                                    f"{obs.rate_date.isoformat()}:{obs.source_mode.value}"
                                ),
                                payload={
                                    "provider_code": FRANKFURTER_PROVIDER_CODE,
                                    "base_currency": obs.base_currency,
                                    "quote_currency": obs.quote_currency,
                                    "rate_date": obs.rate_date.isoformat(),
                                    "rate": str(obs.rate),
                                    "source_mode": obs.source_mode.value,
                                    "ingestion_timestamp": datetime.now(timezone.utc).isoformat(),
                                },
                            )
                    except Exception as rec_exc:
                        run.rates_rejected += 1
                        errors.append(f"{obs.base_currency}/{obs.quote_currency}@{obs.rate_date}: {rec_exc}")
                        if self.event_publisher:
                            await self.event_publisher.publish(
                                event_type=EventType.FX_RATE_REJECTED,
                                correlation_id=correlation_id,
                                payload={"error": str(rec_exc)},
                            )
                await self.session.commit()
            except Exception as chunk_exc:
                errors.append(f"{chunk_start}..{chunk_end}: {chunk_exc}")
                logger.warning("FX chunk %s..%s failed: %s", chunk_start, chunk_end, chunk_exc)
                await self.session.rollback()

            chunk_start = chunk_end + timedelta(days=1)

        if errors and (run.rates_inserted + run.rates_updated) > 0:
            run.status = DiscoveryRunStatus.PARTIAL_FAILURE.value
        elif errors and (run.rates_inserted + run.rates_updated) == 0:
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
                    EventType.FX_SYNC_FAILED
                    if run.status == DiscoveryRunStatus.FAILED.value
                    else EventType.FX_SYNC_COMPLETED
                ),
                correlation_id=correlation_id,
                payload={
                    "run_id": run.id,
                    "status": run.status,
                    "rates_fetched": run.rates_fetched,
                    "rates_inserted": run.rates_inserted,
                    "rates_updated": run.rates_updated,
                    "rates_rejected": run.rates_rejected,
                },
            )

        await self.audit_logger.record(
            AuditRecord(
                agent_id=FRANKFURTER_PROVIDER_CODE,
                agent_role=AgentRole.MARKET_DATA,
                action="fx.sync.run",
                outcome=run.status,
                correlation_id=correlation_id,
                metadata={
                    "run_id": run.id,
                    "source_mode": mode.value,
                    "inserted": run.rates_inserted,
                    "updated": run.rates_updated,
                    "rejected": run.rates_rejected,
                },
            )
        )
        return run

