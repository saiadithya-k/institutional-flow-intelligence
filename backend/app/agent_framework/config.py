"""Configuration and safety policy models for agents."""

from pydantic import BaseModel, Field, model_validator

from app.agent_framework.types import AgentRole


class BackoffConfig(BaseModel):
    """Exponential backoff configuration with bounded maximum retries."""

    initial_delay_seconds: float = Field(default=1.0, gt=0.0)
    max_delay_seconds: float = Field(default=60.0, gt=0.0)
    multiplier: float = Field(default=2.0, ge=1.0)
    jitter_ratio: float = Field(default=0.1, ge=0.0, le=1.0)
    max_retries: int = Field(default=5, ge=0, le=50)

    @model_validator(mode="after")
    def validate_bounds(self) -> "BackoffConfig":
        if self.max_delay_seconds < self.initial_delay_seconds:
            raise ValueError("max_delay_seconds must be >= initial_delay_seconds.")
        return self


class CircuitBreakerConfig(BaseModel):
    """Circuit breaker thresholds and cooldown settings."""

    failure_threshold: int = Field(default=5, ge=1)
    recovery_timeout_seconds: float = Field(default=30.0, gt=0.0)
    half_open_max_calls: int = Field(default=2, ge=1)


class AgentSafetyPolicy(BaseModel):
    """Mandatory safety constraints enforced across all agents."""

    paper_trading_only: bool = True
    live_trading_allowed: bool = False
    require_risk_validation_for_rl: bool = True
    reject_stale_or_invalid_data: bool = True
    require_human_approval_for_sensitive_changes: bool = True

    @model_validator(mode="after")
    def enforce_invariants(self) -> "AgentSafetyPolicy":
        if not self.paper_trading_only or self.live_trading_allowed:
            raise ValueError(
                "Safety violation: live trading is disabled and paper_trading_only must be True."
            )
        if not self.require_risk_validation_for_rl:
            raise ValueError(
                "Safety violation: RL actions must pass through independent risk validation."
            )
        if not self.reject_stale_or_invalid_data:
            raise ValueError(
                "Safety violation: invalid or stale market data must be rejected."
            )
        if not self.require_human_approval_for_sensitive_changes:
            raise ValueError(
                "Safety violation: sensitive changes require human approval."
            )
        return self


class AgentConfig(BaseModel):
    """Configuration for an individual agent instance."""

    agent_id: str = Field(min_length=1, max_length=128)
    role: AgentRole
    enabled: bool = True
    stream_group: str = Field(default="ifi-agents", min_length=1)
    heartbeat_interval_seconds: float = Field(default=10.0, gt=0.0)
    backoff: BackoffConfig = Field(default_factory=BackoffConfig)
    circuit_breaker: CircuitBreakerConfig = Field(default_factory=CircuitBreakerConfig)
    safety: AgentSafetyPolicy = Field(default_factory=AgentSafetyPolicy)

