"""Agent framework integration interfaces for future Market Data, Data Quality, and Provider Health agents."""

from abc import abstractmethod

from app.agent_framework.base import BaseAgent
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    ProviderHealthInfo,
)


class MarketDataAgentInterface(BaseAgent):
    """Contract for the future Market Data Agent (M2.2+)."""

    @abstractmethod
    async def trigger_instrument_sync(
        self, provider_code: str, exchange_code: str
    ) -> dict[str, int | str]:
        """Trigger provider-independent instrument discovery synchronization."""


class DataQualityAgentInterface(BaseAgent):
    """Contract for the future Data Quality Agent (M2.2+)."""

    @abstractmethod
    async def validate_instrument_record(
        self, record: DiscoveredInstrumentRecord
    ) -> tuple[bool, str | None]:
        """Validate an incoming instrument record; returns (is_valid, rejection_reason)."""


class ProviderHealthAgentInterface(BaseAgent):
    """Contract for the future Provider Health Agent (M2.2+)."""

    @abstractmethod
    async def check_provider_health(self, provider_code: str) -> ProviderHealthInfo:
        """Evaluate provider availability and latency."""

