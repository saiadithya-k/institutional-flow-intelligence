"""Redis Streams event publisher for Binance Spot market data."""

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.config import BackoffConfig
from app.agent_framework.events import AgentEvent, EventType
from app.agent_framework.reliability import ExponentialBackoffPolicy
from app.agent_framework.types import AgentRole
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import (
    DataAccessPolicyService,
    enforce_derived_output_access,
    enforce_shared_pipeline_access,
)
from app.entitlements.schemas import DerivedOutputLineage

logger = logging.getLogger(__name__)


class BinanceEventPublisher:
    """Publishes versioned AgentEvent envelopes to Redis Streams with bounded retry."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        source_agent_id: str = "binance_spot_provider",
        max_retries: int = 3,
        stream_maxlen: int = 10_000,
        audit_logger: AuditLogger | None = None,
        policy_service: DataAccessPolicyService | None = None,
    ) -> None:
        self.redis = redis_client
        self.source_agent_id = source_agent_id
        self.stream_maxlen = stream_maxlen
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

    async def publish_event(self, event: AgentEvent) -> str | None:
        """Publish an AgentEvent to its Redis Stream; returns stream entry ID or None on failure."""
        enforce_shared_pipeline_access(
            self.policy_service,
            event.payload.get("provider_code") or self.source_agent_id,
            purposes=[DataPurpose.INGESTION],
            target_scope=DataAccessScope.TEAM,
            target_is_shared_pipeline=True,
        )
        derived_sources = event.payload.get("derived_sources")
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

        fields = event.to_stream_fields()
        attempt = 0
        while True:
            attempt += 1
            try:
                entry_id = await self.redis.xadd(
                    event.stream_name,
                    fields,
                    maxlen=self.stream_maxlen,
                    approximate=True,
                )
                self.published_count += 1
                return str(entry_id)
            except Exception as exc:
                self.last_error = str(exc)
                if self.backoff.can_retry(attempt):
                    await asyncio.sleep(self.backoff.compute_delay(attempt))
                    continue

                self.failed_count += 1
                logger.error(
                    "Failed to publish %s to Redis after %d attempts: %s",
                    event.event_type.value,
                    attempt,
                    exc,
                )
                await self.audit_logger.record(
                    AuditRecord(
                        agent_id=self.source_agent_id,
                        agent_role=AgentRole.MARKET_DATA,
                        action="redis.publish.failed",
                        outcome="dropped",
                        correlation_id=event.correlation_id,
                        metadata={
                            "event_id": event.event_id,
                            "event_type": event.event_type.value,
                            "error": str(exc),
                        },
                    )
                )
                return None

    def build_market_event(
        self,
        *,
        event_type: EventType,
        exchange_code: str,
        instrument_id: int | str,
        exchange_timestamp: datetime | None,
        payload: dict[str, Any],
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> AgentEvent:
        """Construct a versioned AgentEvent with full provenance metadata."""
        return AgentEvent(
            event_type=event_type,
            schema_version="1.0.0",
            correlation_id=correlation_id or str(uuid4()),
            source_agent_id=self.source_agent_id,
            idempotency_key=idempotency_key,
            payload={
                "source_provider": "binance_spot",
                "exchange": exchange_code,
                "instrument_id": instrument_id,
                "exchange_timestamp": (
                    exchange_timestamp.astimezone(timezone.utc).isoformat()
                    if exchange_timestamp
                    else None
                ),
                "ingestion_timestamp": datetime.now(timezone.utc).isoformat(),
                "data": payload,
            },
        )

