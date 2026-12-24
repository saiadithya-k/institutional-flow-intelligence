"""Core enumerations and status models for the multi-agent framework."""

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class AgentRole(str, Enum):
    """Reserved roles for the 13 Institutional Flow Intelligence agents."""

    SUPERVISOR = "supervisor"
    MARKET_DATA = "market_data"
    DATA_QUALITY = "data_quality"
    PROVIDER_HEALTH = "provider_health"
    INSTITUTIONAL_FLOW = "institutional_flow"
    MARKET_REGIME = "market_regime"
    PRICE_PREDICTION = "price_prediction"
    REINFORCEMENT_LEARNING = "reinforcement_learning"
    RISK_MANAGEMENT = "risk_management"
    PAPER_EXECUTION = "paper_execution"
    BACKTESTING = "backtesting"
    MODEL_MONITORING = "model_monitoring"
    RECOVERY_DIAGNOSTICS = "recovery_diagnostics"


class AgentState(str, Enum):
    """Lifecycle states of an agent instance."""

    CREATED = "created"
    INITIALIZING = "initializing"
    RUNNING = "running"
    DEGRADED = "degraded"
    PAUSED = "paused"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class HealthStatus(str, Enum):
    """Operational health status reported by an agent."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class ErrorCategory(str, Enum):
    """Standardized error categories for diagnostics and recovery."""

    TRANSIENT = "transient"
    DATA_QUALITY = "data_quality"
    CONNECTIVITY = "connectivity"
    CONFIGURATION = "configuration"
    SAFETY_VIOLATION = "safety_violation"
    INTERNAL = "internal"


class ErrorSeverity(str, Enum):
    """Severity levels for agent errors."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AgentHealthReport(BaseModel):
    """Structured health report returned by an agent."""

    agent_id: str
    role: AgentRole
    state: AgentState
    status: HealthStatus
    message: str = "OK"
    details: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

