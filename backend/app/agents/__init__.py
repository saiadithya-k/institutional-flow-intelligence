"""Concrete operational IFI agents, reserved role registry, and runtime bootstrap (M3.5)."""

from app.agent_framework.types import AgentRole
from app.agents.bootstrap import AgentAndWorkerRuntimeBootstrap
from app.agents.operational import (
    BaseOperationalAgent,
    DataQualityAgent,
    InstitutionalFlowAgent,
    MarketDataAgent,
    ProviderHealthAgent,
    RecoveryDiagnosticsAgent,
    SupervisorAgent,
)
from app.agents.schemas import (
    AgentExecutionInput,
    AgentExecutionResult,
    AgentRuntimeMetrics,
)

RESERVED_AGENT_ROLES: dict[AgentRole, str] = {
    AgentRole.SUPERVISOR: "Coordinates active IFI agents and monitors overall system health.",
    AgentRole.MARKET_DATA: "Tracks registered market-data providers and market ingestion readiness.",
    AgentRole.DATA_QUALITY: "Validates incoming market-data intervals, staleness, and duplicates.",
    AgentRole.PROVIDER_HEALTH: "Monitors provider availability without bypassing entitlement boundaries.",
    AgentRole.INSTITUTIONAL_FLOW: "Coordinates institutional activity, accumulation/distribution, MTF & ranking.",
    AgentRole.MARKET_REGIME: "Reserved for future market-regime classification.",
    AgentRole.PRICE_PREDICTION: "Reserved for future price-prediction models.",
    AgentRole.REINFORCEMENT_LEARNING: "Reserved for future RL policy evaluation under strict risk gates.",
    AgentRole.RISK_MANAGEMENT: "Reserved for future independent risk validation.",
    AgentRole.PAPER_EXECUTION: "Reserved for future paper-only trade execution.",
    AgentRole.BACKTESTING: "Reserved for future historical strategy backtesting.",
    AgentRole.MODEL_MONITORING: "Reserved for future model drift and performance monitoring.",
    AgentRole.RECOVERY_DIAGNOSTICS: "Diagnoses worker/pipeline/DLQ errors and recommends safe recovery.",
}

__all__ = [
    "RESERVED_AGENT_ROLES",
    "AgentAndWorkerRuntimeBootstrap",
    "AgentExecutionInput",
    "AgentExecutionResult",
    "AgentRuntimeMetrics",
    "BaseOperationalAgent",
    "DataQualityAgent",
    "InstitutionalFlowAgent",
    "MarketDataAgent",
    "ProviderHealthAgent",
    "RecoveryDiagnosticsAgent",
    "SupervisorAgent",
]
