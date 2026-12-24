"""Unit tests for the multi-agent infrastructure foundation."""

import pytest
from pydantic import ValidationError

from app.agent_framework import (
    AgentConfig,
    AgentEvent,
    AgentHealthReport,
    AgentLifecycleManager,
    AgentRegistry,
    AgentRole,
    AgentSafetyPolicy,
    AgentState,
    BackoffConfig,
    BaseAgent,
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerState,
    ErrorCategory,
    ErrorRecord,
    ErrorSeverity,
    EventType,
    ExponentialBackoffPolicy,
    HealthStatus,
    HumanApprovalRequest,
    InMemoryErrorRegistry,
    RecoveryDecision,
    STREAM_NAMES,
    StructuredAuditLogger,
)
from app.agents import RESERVED_AGENT_ROLES


class DummyAgent(BaseAgent):
    """Concrete BaseAgent implementation for testing lifecycle hooks."""

    def __init__(self, config: AgentConfig, audit_logger: StructuredAuditLogger) -> None:
        super().__init__(config, audit_logger=audit_logger)
        self.initialized = False
        self.started = False
        self.stopped = False

    async def on_initialize(self) -> None:
        self.initialized = True

    async def on_start(self) -> None:
        self.started = True

    async def on_stop(self) -> None:
        self.stopped = True

    async def on_health_check(self) -> AgentHealthReport:
        return AgentHealthReport(
            agent_id=self.agent_id,
            role=self.role,
            state=self.state,
            status=HealthStatus.HEALTHY
            if self.state == AgentState.RUNNING
            else HealthStatus.DEGRADED,
            message="ok" if self.state == AgentState.RUNNING else "not running",
        )


def test_reserved_agent_roles_count_and_completeness() -> None:
    """All 13 planned agent roles are reserved in app.agents."""
    assert len(AgentRole) == 13
    assert set(RESERVED_AGENT_ROLES.keys()) == set(AgentRole)


def test_safety_policy_enforces_paper_only_and_risk_gates() -> None:
    """Safety policy rejects live trading or disabled risk/data/approval guards."""
    policy = AgentSafetyPolicy()
    assert policy.paper_trading_only is True
    assert policy.live_trading_allowed is False

    with pytest.raises(ValidationError):
        AgentSafetyPolicy(live_trading_allowed=True)

    with pytest.raises(ValidationError):
        AgentSafetyPolicy(paper_trading_only=False)

    with pytest.raises(ValidationError):
        AgentSafetyPolicy(require_risk_validation_for_rl=False)

    with pytest.raises(ValidationError):
        AgentSafetyPolicy(reject_stale_or_invalid_data=False)

    with pytest.raises(ValidationError):
        AgentSafetyPolicy(require_human_approval_for_sensitive_changes=False)


def test_all_ten_event_types_and_stream_serialization() -> None:
    """All 10 core event contracts + M2.1 discovery events map to Redis streams and round-trip cleanly."""
    core_events = {
        EventType.MARKET_TRADE_RECEIVED,
        EventType.MARKET_DATA_VALIDATED,
        EventType.MARKET_DATA_REJECTED,
        EventType.MARKET_PROVIDER_DISCONNECTED,
        EventType.MARKET_PROVIDER_RECONNECTED,
        EventType.INSTITUTIONAL_SIGNAL_GENERATED,
        EventType.RANKING_UPDATED,
        EventType.AGENT_HEALTH_CHANGED,
        EventType.AGENT_ERROR_DETECTED,
        EventType.AGENT_RECOVERY_COMPLETED,
    }
    discovery_events = {
        EventType.INSTRUMENT_DISCOVERED,
        EventType.INSTRUMENT_UPDATED,
        EventType.INSTRUMENT_DISCOVERY_COMPLETED,
        EventType.INSTRUMENT_DISCOVERY_FAILED,
    }
    assert core_events.issubset(set(EventType))
    assert discovery_events.issubset(set(EventType))
    assert set(STREAM_NAMES.keys()) == set(EventType)

    event = AgentEvent(
        event_type=EventType.INSTITUTIONAL_SIGNAL_GENERATED,
        source_agent_id="inst-flow-1",
        correlation_id="corr-123",
        payload={"symbol": "AAPL", "score": 0.91},
    )
    fields = event.to_stream_fields()
    restored = AgentEvent.from_stream_fields(fields)

    assert restored.event_id == event.event_id
    assert restored.event_type == EventType.INSTITUTIONAL_SIGNAL_GENERATED
    assert restored.schema_version == "1.0.0"
    assert restored.correlation_id == "corr-123"
    assert restored.source_agent_id == "inst-flow-1"
    assert restored.payload == {"symbol": "AAPL", "score": 0.91}
    assert event.stream_name == "ifi:stream:signals.institutional"


async def test_base_agent_lifecycle_and_audit_logging() -> None:
    """BaseAgent transitions through lifecycle states and records audit entries."""
    audit = StructuredAuditLogger()
    config = AgentConfig(agent_id="supervisor-1", role=AgentRole.SUPERVISOR)
    agent = DummyAgent(config, audit_logger=audit)

    assert agent.state == AgentState.CREATED
    await agent.initialize()
    assert agent.initialized is True
    assert agent.state == AgentState.INITIALIZING

    await agent.start()
    assert agent.started is True
    assert agent.state == AgentState.RUNNING

    await agent.pause("maintenance")
    assert agent.state == AgentState.PAUSED

    await agent.resume()
    assert agent.state == AgentState.RUNNING

    await agent.enter_degraded_mode("feed_lag", correlation_id="corr-42")
    assert agent.state == AgentState.DEGRADED
    assert agent.health_status == HealthStatus.DEGRADED

    await agent.stop()
    assert agent.stopped is True
    assert agent.state == AgentState.STOPPED

    actions = [rec.action for rec in audit.records]
    assert actions == [
        "agent.initialize",
        "agent.start",
        "agent.pause",
        "agent.resume",
        "agent.degraded",
        "agent.stop",
    ]


async def test_agent_registry_and_lifecycle_manager() -> None:
    """AgentRegistry and AgentLifecycleManager manage multiple agents cleanly."""
    audit = StructuredAuditLogger()
    registry = AgentRegistry()
    a1 = DummyAgent(
        AgentConfig(agent_id="md-1", role=AgentRole.MARKET_DATA), audit_logger=audit
    )
    a2 = DummyAgent(
        AgentConfig(agent_id="dq-1", role=AgentRole.DATA_QUALITY), audit_logger=audit
    )

    registry.register(a1)
    registry.register(a2)
    assert registry.count == 2

    with pytest.raises(ValueError):
        registry.register(a1)

    manager = AgentLifecycleManager(registry)
    await manager.initialize_all()
    await manager.start_all()

    reports = await manager.health_summary()
    assert len(reports) == 2
    assert all(r.status == HealthStatus.HEALTHY for r in reports)

    await manager.stop_all()
    assert a1.state == AgentState.STOPPED
    assert a2.state == AgentState.STOPPED


def test_exponential_backoff_and_circuit_breaker() -> None:
    """Backoff caps delays and CircuitBreaker trips after failure threshold."""
    backoff = ExponentialBackoffPolicy(
        BackoffConfig(initial_delay_seconds=1.0, max_delay_seconds=5.0, multiplier=2.0)
    )
    assert backoff.compute_delay(1, apply_jitter=False) == 1.0
    assert backoff.compute_delay(2, apply_jitter=False) == 2.0
    assert backoff.compute_delay(3, apply_jitter=False) == 4.0
    assert backoff.compute_delay(4, apply_jitter=False) == 5.0

    breaker = CircuitBreaker(
        "market-feed",
        CircuitBreakerConfig(failure_threshold=2, recovery_timeout_seconds=60.0),
    )
    assert breaker.state == CircuitBreakerState.CLOSED
    assert breaker.allow_request() is True

    breaker.record_failure()
    assert breaker.state == CircuitBreakerState.CLOSED
    breaker.record_failure()
    assert breaker.state == CircuitBreakerState.OPEN
    assert breaker.allow_request() is False

    breaker.record_success()
    assert breaker.state == CircuitBreakerState.CLOSED


async def test_error_registry_and_human_approval_gate() -> None:
    """ErrorRegistry tracks errors and sensitive recovery decisions require approval."""
    registry = InMemoryErrorRegistry()
    err = ErrorRecord(
        agent_id="rl-1",
        category=ErrorCategory.SAFETY_VIOLATION,
        severity=ErrorSeverity.HIGH,
        message="Proposed action exceeded exposure cap",
    )
    await registry.register_error(err)
    recent = await registry.get_recent_errors("rl-1")
    assert len(recent) == 1
    assert recent[0].resolved is False

    assert await registry.mark_resolved(err.error_id) is True
    assert (await registry.get_recent_errors("rl-1"))[0].resolved is True

    sensitive_decision = RecoveryDecision(
        strategy_name="model_rollback",
        action="rollback_rl_weights",
        requires_human_approval=True,
        modifies_trading_model=True,
    )
    assert sensitive_decision.can_auto_execute() is False

    sensitive_decision.approval_request = HumanApprovalRequest(
        agent_id="rl-1",
        proposed_action="rollback_rl_weights",
        reason="Drift detected",
        approved=True,
        approved_by="operator@ifi",
    )
    assert sensitive_decision.can_auto_execute() is True


async def test_base_agent_invalid_lifecycle_transitions_rejected() -> None:
    """Invalid lifecycle transitions raise RuntimeError."""
    audit = StructuredAuditLogger()
    agent = DummyAgent(
        AgentConfig(agent_id="guard-1", role=AgentRole.SUPERVISOR),
        audit_logger=audit,
    )

    with pytest.raises(RuntimeError):
        await agent.start()

    with pytest.raises(RuntimeError):
        await agent.pause("too_early")

    await agent.initialize()
    await agent.start()

    with pytest.raises(RuntimeError):
        await agent.initialize()

    with pytest.raises(RuntimeError):
        await agent.resume()


def test_backoff_enforces_max_retries_and_circuit_breaker_half_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Backoff rejects attempts beyond max_retries; CircuitBreaker recovers via HALF_OPEN."""
    backoff = ExponentialBackoffPolicy(
        BackoffConfig(
            initial_delay_seconds=1.0,
            max_delay_seconds=10.0,
            multiplier=2.0,
            max_retries=3,
        )
    )
    assert backoff.can_retry(1) is True
    assert backoff.can_retry(3) is True
    assert backoff.can_retry(4) is False
    with pytest.raises(ValueError):
        backoff.compute_delay(4)

    now = [100.0]
    monkeypatch.setattr("app.agent_framework.reliability.time.monotonic", lambda: now[0])

    breaker = CircuitBreaker(
        "provider-api",
        CircuitBreakerConfig(
            failure_threshold=1,
            recovery_timeout_seconds=10.0,
            half_open_max_calls=1,
        ),
    )
    breaker.record_failure()
    assert breaker.state == CircuitBreakerState.OPEN
    assert breaker.allow_request() is False

    now[0] = 111.0
    assert breaker.state == CircuitBreakerState.HALF_OPEN
    assert breaker.allow_request() is True
    assert breaker.allow_request() is False

    breaker.record_success()
    assert breaker.state == CircuitBreakerState.CLOSED


def test_event_schema_version_validation() -> None:
    """AgentEvent enforces semantic version format for schema_version."""
    with pytest.raises(ValidationError):
        AgentEvent(
            event_type=EventType.MARKET_TRADE_RECEIVED,
            source_agent_id="md-1",
            schema_version="v1",
        )


