"""Comprehensive tests for M3.5 Operational IFI Agents & Worker Activation."""

import asyncio
from datetime import datetime, timezone
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import from_url as redis_from_url

from app.agent_framework.types import AgentState
from app.agents import (
    AgentAndWorkerRuntimeBootstrap,
    AgentExecutionInput,
    DataQualityAgent,
    InstitutionalFlowAgent,
    MarketDataAgent,
    ProviderHealthAgent,
    RecoveryDiagnosticsAgent,
    SupervisorAgent,
)
from app.core.config import Settings
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.events_backbone import EventBackboneService, StandardEventEnvelope
from app.main import create_app
from app.market_data.orchestration.service import IntelligencePipelineService
from app.market_data.scheduler.service import WindowSchedulerService
from app.monitoring.service import PipelineMonitoringService

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _approved_policy() -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for code in ("BINANCE", "UPSTOX"):
        rec = reg.get(code)
        if rec is not None:
            reg.register(
                rec.model_copy(
                    update={
                        "authorization_status": AuthorizationStatus.APPROVED,
                        "allowed_team_display": rec.access_scope != DataAccessScope.PERSONAL,
                    }
                ),
                actor="pytest",
                replace=True,
            )
    return DataAccessPolicyService(reg)


@pytest.mark.asyncio
async def test_all_six_operational_agents_lifecycle_execution_and_restrictions() -> None:
    policy = _approved_policy()
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    await redis.delete("ifi:stream:agent.events", "ifi:stream:market_flow.events", "ifi:personal:agent.events")
    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    mon = PipelineMonitoringService(event_backbone_service=backbone)

    agents = [
        MarketDataAgent(policy_service=policy, event_backbone=backbone),
        DataQualityAgent(policy_service=policy, event_backbone=backbone),
        ProviderHealthAgent(policy_service=policy, event_backbone=backbone),
        InstitutionalFlowAgent(policy_service=policy, event_backbone=backbone),
        RecoveryDiagnosticsAgent(monitoring_service=mon, policy_service=policy, event_backbone=backbone),
        SupervisorAgent(policy_service=policy, event_backbone=backbone),
    ]

    for ag in agents:
        await ag.initialize()
        await ag.start()
        assert ag.state == AgentState.RUNNING
        res = await ag.execute(
            AgentExecutionInput(
                provider_code="FRANKFURTER",
                market="FX",
                exchange="FRANKFURTER",
                payload={"buying_strength": 78.0, "selling_strength": 40.0, "staleness_seconds": 400.0},
            )
        )
        assert res.success is True
        assert ag.runtime_metrics.execution_count == 1
        assert ag.runtime_metrics.last_successful_execution_at is not None
        rep = await ag.health_check()
        assert rep.status.value == "healthy"

        # Personal Upstox data blocked from TEAM scope
        with pytest.raises(DataAccessDeniedError):
            await ag.execute(
                AgentExecutionInput(
                    provider_code="UPSTOX",
                    market="INDIA",
                    exchange="NSE",
                    access_scope=DataAccessScope.TEAM,
                )
            )
        await ag.stop()
        assert ag.state == AgentState.STOPPED

    assert await redis.xlen("ifi:stream:agent.events") >= 6
    assert await redis.xlen("ifi:stream:market_flow.events") >= 2
    await redis.delete("ifi:stream:agent.events", "ifi:stream:market_flow.events")
    await redis.aclose()


@pytest.mark.asyncio
async def test_bootstrap_workers_distributed_lock_restart_and_apis() -> None:
    policy = _approved_policy()
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    await redis.delete("ifi:lock:scheduler_cycle", "ifi:stream:market.raw", "ifi:stream:agent.events")

    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL=TEST_REDIS_URL,
        APP_ENV="development",
        ENABLE_BACKGROUND_WORKERS=True,
        ENABLE_SCHEDULER_JOBS=True,
        SCHEDULER_TICK_INTERVAL_SECONDS=60.0,
        ENABLE_LIVE_TRADING=False,
    )
    backbone = EventBackboneService(redis_client=redis, policy_service=policy)
    orch = IntelligencePipelineService(policy_service=policy)
    scheduler = WindowSchedulerService(policy_service=policy, orchestration_service=orch, redis_client=redis)
    mon = PipelineMonitoringService(
        orchestration_service=orch,
        event_backbone_service=backbone,
        scheduler_service=scheduler,
    )

    boot = AgentAndWorkerRuntimeBootstrap(
        settings=settings,
        policy_service=policy,
        event_backbone=backbone,
        scheduler_service=scheduler,
        monitoring_service=mon,
        redis_client=redis,
    )
    await boot.start(start_workers=True)
    assert boot.registry.count == 6
    assert scheduler.health_summary()["workers_registered"] == 1
    assert scheduler.health_summary()["workers_running"] == 1
    assert mon.get_scheduler_snapshot().registered_jobs == 5

    # Distributed lock prevents duplicate cycle execution across multiple instances
    ran1 = await boot.run_scheduled_cycle()
    ran2 = await boot.run_scheduled_cycle()
    assert ran1 is True
    assert ran2 is False

    # Publish synthetic event to Redis stream -> autonomous worker processes it
    await backbone.publish(
        stream_name="ifi:stream:market.raw",
        envelope=StandardEventEnvelope(
            event_id=f"m35-syn-{uuid4().hex[:8]}",
            event_type="market.trade.received",
            producer="BINANCE",
            provider_code="BINANCE",
            event_timestamp=datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc),
            idempotency_key=f"m35-idem-{uuid4().hex[:8]}",
            payload={"market": "CRYPTO", "exchange": "BINANCE", "synthetic": True},
        ),
    )
    for _ in range(40):
        if len(mon.list_pipelines()) >= 1:
            break
        await asyncio.sleep(0.05)
    assert len(mon.list_pipelines()) >= 1

    # Graceful shutdown & clean restart without duplicate workers/jobs
    await boot.stop()
    assert scheduler.health_summary()["workers_running"] == 0
    await boot.start(start_workers=True)
    assert boot.registry.count == 6
    assert scheduler.health_summary()["workers_registered"] == 1
    assert mon.get_scheduler_snapshot().registered_jobs == 5
    await boot.stop()

    # FastAPI TestClient verification in testing mode (workers disabled by default in testing)
    app = create_app(
        Settings(
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
            APP_ENV="testing",
            ENABLE_LIVE_TRADING=False,
        )
    )
    with TestClient(app) as client:
        agents_resp = client.get("/api/v1/monitoring/agents")
        assert agents_resp.status_code == 200
        assert agents_resp.json()["total"] == 6
        assert client.get("/api/v1/monitoring/scheduler").json()["registered_jobs"] == 5

    await redis.delete("ifi:lock:scheduler_cycle", "ifi:stream:market.raw", "ifi:stream:agent.events")
    await redis.aclose()
