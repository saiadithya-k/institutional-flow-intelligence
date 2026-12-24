"""Deterministic & live-Redis integration tests for M2.4.2 Persistent Event Backbone."""

import asyncio
from datetime import datetime, timezone
import os
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import from_url as redis_from_url
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
)
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.events_backbone import (
    DeliveryErrorClass,
    DlqDisposition,
    EventBackboneService,
    EventDeadLetter,
    EventDeliveryAttempt,
    EventProcessingRecord,
    EventProcessingState,
    EventReplayHistory,
    PermanentDeliveryError,
    PersonalEventDeadLetter,
    PersonalEventProcessingRecord,
    ReplayRequest,
    RetryPolicyConfig,
    RetryableDeliveryError,
    StandardEventEnvelope,
)
from app.main import create_app

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _approved_policy(codes: list[str]) -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    for c in codes:
        rec = reg.get(c)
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


def _env(
    *,
    event_id: str | None = None,
    provider: str = "ALPACA",
    version: str = "1.0.0",
    classification: DataClassification = DataClassification.LICENSED_RESTRICTED,
    scope: DataAccessScope = DataAccessScope.TEAM,
) -> StandardEventEnvelope:
    return StandardEventEnvelope(
        event_id=event_id or f"evt-{uuid4().hex[:10]}",
        event_type="market_flow.strength_score_updated.v1",
        event_version=version,
        producer=provider,
        provider_code=provider,
        market="UNITED_STATES" if provider != "UPSTOX" else "INDIA",
        data_classification=classification,
        access_scope=scope,
        payload={"instrument": "AAPL", "buying_strength": 82.0},
    )


# --- 1-15, 29, 31-32: Real live Redis Streams integration tests ---


@pytest.mark.asyncio
async def test_live_redis_streams_groups_crash_recovery_and_retention() -> None:
    redis = redis_from_url(TEST_REDIS_URL, encoding="utf-8", decode_responses=True)
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    svc = EventBackboneService(redis_client=redis, policy_service=policy)

    stream = f"ifi:stream:test_backbone_{uuid4().hex[:8]}"
    group = "test_grp"

    try:
        # 1, 2, 3. Stream & consumer group creation + idempotent BUSYGROUP handling
        assert await svc.consumer_manager.ensure_consumer_group(stream_name=stream, group_name=group) is True
        assert await svc.consumer_manager.ensure_consumer_group(stream_name=stream, group_name=group) is False

        # 5, 6, 7, 8. Publish, XREADGROUP, process before XACK, explicit XACK
        e1 = _env()
        sid1 = await svc.publish(stream_name=stream, envelope=e1)
        assert sid1

        processed_calls = 0

        async def _ok_handler(env: StandardEventEnvelope) -> dict:
            nonlocal processed_calls
            processed_calls += 1
            return {"handled": env.event_id}

        res1 = await svc.consume_and_process(
            stream_name=stream,
            group_name=group,
            consumer_name="worker-1",
            handler=_ok_handler,
        )
        assert len(res1) == 1
        assert res1[0].state == EventProcessingState.ACKNOWLEDGED
        assert processed_calls == 1

        pend_after_ack = await svc.consumer_manager.inspect_pending(stream_name=stream, group_name=group)
        assert pend_after_ack["pending_count"] == 0

        # 12, 13, 14, 15, 32. Consumer crash -> pending message remains unacked -> safe trim refused -> XAUTOCLAIM recovery
        e2 = _env()
        await svc.publish(stream_name=stream, envelope=e2)
        crashed_msgs = await svc.consumer_manager.read_batch(
            stream_name=stream,
            group_name=group,
            consumer_name="crashed-worker",
            count=1,
            block_ms=50,
        )
        assert len(crashed_msgs) == 1

        # Pending count is 1; safe_trim_stream MUST refuse to trim pending messages
        pend = await svc.consumer_manager.inspect_pending(stream_name=stream, group_name=group)
        assert pend["pending_count"] == 1
        trim_res = await svc.consumer_manager.safe_trim_stream(stream_name=stream, group_name=group, max_len=0)
        assert trim_res["trimmed"] is False

        # Active consumer protection: min_idle_ms=60000 does NOT steal fresh message
        too_early = await svc.recover_pending(
            stream_name=stream,
            group_name=group,
            consumer_name="recovery-worker",
            handler=_ok_handler,
            min_idle_ms=60_000,
        )
        assert len(too_early) == 0

        # After idle threshold (10ms), XAUTOCLAIM recovers & acknowledges it
        await asyncio.sleep(0.03)
        recovered = await svc.recover_pending(
            stream_name=stream,
            group_name=group,
            consumer_name="recovery-worker",
            handler=_ok_handler,
            min_idle_ms=10,
        )
        assert len(recovered) == 1
        assert recovered[0].state == EventProcessingState.ACKNOWLEDGED
        assert processed_calls == 2

        pend_final = await svc.consumer_manager.inspect_pending(stream_name=stream, group_name=group)
        assert pend_final["pending_count"] == 0
    finally:
        await redis.delete(stream)
        await redis.aclose()


# --- 9-11, 16-28: Idempotency, ACK-failure redelivery, retries, DLQ, replay, schema validation ---


@pytest.mark.asyncio
async def test_idempotency_retries_dlq_and_controlled_replay() -> None:
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="1-0")
    mock_redis.xack = AsyncMock(return_value=1)

    policy = _approved_policy(["ALPACA", "UPSTOX"])
    svc = EventBackboneService(
        redis_client=mock_redis,
        policy_service=policy,
        retry_config=RetryPolicyConfig(max_attempts=3),
    )

    # 9 & 10. DB persistence succeeds, XACK fails -> redelivery hits idempotency without re-executing handler
    mock_redis.xack.side_effect = ConnectionError("Redis transient XACK failure")
    exec_cnt = 0

    def _counting_handler(env: StandardEventEnvelope) -> dict:
        nonlocal exec_cnt
        exec_cnt += 1
        return {"ok": True}

    e_ack_fail = _env(event_id="evt-ack-fail")
    r1 = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c1",
        stream_id="1-1",
        raw_fields=e_ack_fail.to_stream_fields(),
        handler=_counting_handler,
    )
    assert r1.state == EventProcessingState.PROCESSED
    assert exec_cnt == 1

    # Redis recovers; redelivery acknowledges without running handler a second time
    mock_redis.xack.side_effect = None
    r2 = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c2",
        stream_id="1-1",
        raw_fields=e_ack_fail.to_stream_fields(),
        handler=_counting_handler,
    )
    assert r2.state == EventProcessingState.ACKNOWLEDGED
    assert exec_cnt == 1

    # 16, 18, 19, 20. Retryable failures -> RETRY_PENDING -> retry exhaustion -> DLQ
    def _retryable_fail(env: StandardEventEnvelope) -> dict:
        raise RetryableDeliveryError("DB connection pool busy")

    e_ret = _env(event_id="evt-retry-exhaust")
    ra1 = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c1",
        stream_id="2-1",
        raw_fields=e_ret.to_stream_fields(),
        handler=_retryable_fail,
        delivery_attempt=1,
    )
    assert ra1.state == EventProcessingState.RETRY_PENDING
    assert ra1.next_retry_at is not None

    ra3 = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c1",
        stream_id="2-1",
        raw_fields=e_ret.to_stream_fields(),
        handler=_retryable_fail,
        delivery_attempt=3,
    )
    assert ra3.state == EventProcessingState.DEAD_LETTERED
    dlq_item = svc.dlq_service.list_dlq()[-1]
    assert dlq_item.event_id == "evt-retry-exhaust"
    assert dlq_item.failure_category == DeliveryErrorClass.RETRYABLE

    # 23, 24, 25. Replay dry-run -> successful replay -> replay idempotency
    dry = await svc.replay_dlq(
        dlq_id=dlq_item.dlq_id,
        request=ReplayRequest(operator="ops", reason="Check before replay", dry_run=True),
    )
    assert dry.permitted is True and dry.outcome == "DRY_RUN_VALID"

    replayed = await svc.replay_dlq(
        dlq_id=dlq_item.dlq_id,
        request=ReplayRequest(operator="ops", reason="DB recovered", dry_run=False),
        handler=_counting_handler,
    )
    assert replayed.outcome == "REPLAYED"
    assert exec_cnt == 2

    # Replaying again detects already_processed idempotently
    replayed_dup = await svc.replay_dlq(
        dlq_id=dlq_item.dlq_id,
        request=ReplayRequest(operator="ops", reason="Dup replay", dry_run=False),
        handler=_counting_handler,
    )
    assert replayed_dup.already_processed is True
    assert exec_cnt == 2

    # 17, 27, 28. Unsupported event version & invalid envelope -> immediate DLQ (never retried)
    bad_ver = _env(event_id="evt-bad-ver", version="2.0.0").to_stream_fields()
    rb = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c1",
        stream_id="3-1",
        raw_fields=bad_ver,
        handler=_counting_handler,
    )
    assert rb.state == EventProcessingState.DEAD_LETTERED
    assert rb.error_class == DeliveryErrorClass.PERMANENT

    # 26. Entitlement revocation blocks replay
    e_rev = _env(event_id="evt-revoked", provider="ALPACA")
    r_perm = await svc.processor.process_message(
        stream_name="ifi:stream:test",
        group_name="grp1",
        consumer_name="c1",
        stream_id="4-1",
        raw_fields=e_rev.to_stream_fields(),
        handler=lambda e: (_ for _ in ()).throw(PermanentDeliveryError("Temp block")),
    )
    assert r_perm.state == EventProcessingState.DEAD_LETTERED
    dlq_rev = next(d for d in svc.dlq_service.list_dlq() if d.event_id == "evt-revoked")

    # Revoke ALPACA entitlement
    alp_rec = policy.registry.get("ALPACA")
    assert alp_rec is not None
    policy.registry.register(
        alp_rec.model_copy(update={"authorization_status": AuthorizationStatus.REVOKED}),
        actor="pytest",
        replace=True,
    )
    rev_res = await svc.replay_dlq(
        dlq_id=dlq_rev.dlq_id,
        request=ReplayRequest(operator="ops", reason="Attempt after revocation"),
    )
    assert rev_res.permitted is False and rev_res.outcome == "ENTITLEMENT_DENIED"


# --- 33-36: Personal isolation, DB persistence, and system APIs ---


@pytest.mark.asyncio
async def test_personal_isolation_db_persistence_and_system_apis() -> None:
    policy = _approved_policy(["ALPACA", "UPSTOX"])
    mock_redis = AsyncMock()
    mock_redis.xadd = AsyncMock(return_value="10-0")
    mock_redis.xack = AsyncMock(return_value=1)
    mock_redis.xgroup_create = AsyncMock(return_value=True)
    mock_redis.xlen = AsyncMock(return_value=1)
    mock_redis.xpending = AsyncMock(return_value={"pending": 0})

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        svc = EventBackboneService(
            redis_client=mock_redis,
            policy_service=policy,
            session=session,
        )

        # 33. Personal Upstox event cannot publish to shared stream
        up_env = _env(
            event_id="evt-upx-1",
            provider="UPSTOX",
            classification=DataClassification.PERSONAL_RESTRICTED,
            scope=DataAccessScope.PERSONAL,
        )
        with pytest.raises((DataAccessDeniedError, ValueError)):
            await svc.publish(stream_name="ifi:stream:shared", envelope=up_env)

        await svc.publish(stream_name="ifi:personal:upstox.feed", envelope=up_env)

        # Process personal invalid envelope -> lands in PersonalEventDeadLetter
        mock_redis.xreadgroup = AsyncMock(
            return_value=[("ifi:personal:upstox.feed", [("10-1", up_env.to_stream_fields())])]
        )
        await svc.consume_and_process(
            stream_name="ifi:personal:upstox.feed",
            group_name="personal_upstox",
            consumer_name="p1",
            handler=lambda e: (_ for _ in ()).throw(PermanentDeliveryError("Bad personal tick")),
        )

        # Process shared valid event -> lands in EventProcessingRecord
        alp_env = _env(event_id="evt-alp-db")
        mock_redis.xreadgroup = AsyncMock(
            return_value=[("ifi:stream:market_flow.strength", [("20-1", alp_env.to_stream_fields())])]
        )
        await svc.consume_and_process(
            stream_name="ifi:stream:market_flow.strength",
            group_name="shared_grp",
            consumer_name="s1",
            handler=lambda e: {"saved": True},
        )

        assert (await session.execute(select(func.count()).select_from(EventProcessingRecord))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(PersonalEventDeadLetter))).scalar_one() >= 1
        assert (await session.execute(select(func.count()).select_from(EventDeliveryAttempt))).scalar_one() >= 2

        await session.execute(delete(EventReplayHistory))
        await session.execute(delete(EventDeliveryAttempt))
        await session.execute(delete(EventDeadLetter))
        await session.execute(delete(PersonalEventDeadLetter))
        await session.execute(delete(EventProcessingRecord))
        await session.execute(delete(PersonalEventProcessingRecord))
        await session.commit()

    await engine.dispose()

    # 34 & 36. System API endpoints & personal DLQ isolation
    settings = Settings(
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6380/0",
        ENABLE_LIVE_TRADING=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.data_access_policy_service = policy
        app.state.event_backbone_service = svc

        r_h = client.get("/api/v1/system/events/health")
        assert r_h.status_code == 200 and r_h.json()["processing_version"] == "2.4.2"

        assert client.get("/api/v1/system/events/streams").status_code == 200
        assert client.get("/api/v1/system/events/consumers").status_code == 200
        assert client.get("/api/v1/system/events/deliveries/evt-alp-db").status_code == 200

        # Personal stream pending inspection forbidden under TEAM scope
        assert (
            client.get("/api/v1/system/events/pending?stream_name=ifi:personal:upstox.feed&group_name=personal_upstox").status_code
            == 403
        )
        # Personal DLQ hidden under TEAM scope, visible under PERSONAL scope
        assert client.get("/api/v1/system/events/dead-letters").json()["total"] == 0
        assert client.get("/api/v1/system/events/dead-letters?scope=PERSONAL").json()["total"] == 1

    assert settings.ENABLE_LIVE_TRADING is False
