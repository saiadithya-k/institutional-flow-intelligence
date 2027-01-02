"""Input, output, and telemetry schemas for operational IFI agents (M3.5)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import DataAccessScope, DataClassification


class AgentExecutionInput(BaseModel):
    """Validated input contract for any operational IFI agent execution."""

    execution_id: UUID = Field(default_factory=uuid4)
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    provider_code: str = "BINANCE"
    market: str = "CRYPTO"
    exchange: str = "BINANCE"
    instrument_id: int | None = None
    timeframe: str = "1m"
    access_scope: DataAccessScope = DataAccessScope.TEAM
    data_classification: DataClassification = DataClassification.PUBLIC
    source_provenance: str = "synthetic_fixture"
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentExecutionResult(BaseModel):
    """Structured, auditable output from an operational IFI agent."""

    execution_id: UUID
    correlation_id: str
    agent_id: str
    role: str
    success: bool
    started_at: datetime
    ended_at: datetime
    duration_ms: float
    source_provenance: str
    outputs: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error_message: str | None = None


class AgentRuntimeMetrics(BaseModel):
    """Live runtime execution telemetry for a registered agent."""

    agent_id: str
    role: str
    state: str
    health_status: str
    execution_count: int = 0
    failure_count: int = 0
    retry_count: int = 0
    last_execution_id: UUID | None = None
    last_successful_execution_at: datetime | None = None
    last_duration_ms: float = 0.0
    last_error: str | None = None
    last_output: dict[str, Any] = Field(default_factory=dict)
    last_warnings: list[str] = Field(default_factory=list)
