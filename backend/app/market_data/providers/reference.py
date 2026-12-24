"""Abstract contract for non-exchange reference-data providers (e.g. FX reference rates)."""

from abc import ABC, abstractmethod
from typing import Any


class ReferenceDataProvider(ABC):
    """Contract for reference-data providers that are not exchange-traded venues."""

    @property
    @abstractmethod
    def provider_code(self) -> str:
        """Unique lowercase provider identifier (e.g. 'frankfurter')."""

    @abstractmethod
    def capabilities(self) -> dict[str, Any]:
        """Return non-sensitive provider capabilities and supported datasets."""

    @abstractmethod
    async def health_check(self) -> dict[str, Any]:
        """Verify provider connectivity and availability."""

