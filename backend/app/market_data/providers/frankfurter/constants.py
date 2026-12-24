"""Constants and source mode definitions for Frankfurter v2 reference data."""

from enum import Enum

FRANKFURTER_PROVIDER_CODE = "frankfurter"

DEFAULT_FX_BASE_CURRENCY = "USD"
DEFAULT_FX_QUOTE_CURRENCIES: tuple[str, ...] = (
    "INR",
    "EUR",
    "GBP",
    "JPY",
    "CHF",
    "CAD",
    "AUD",
    "SGD",
)


class FxSourceMode(str, Enum):
    """Distinguishes blended reference rates from source-specific central bank datasets."""

    FRANKFURTER_BLENDED = "FRANKFURTER_BLENDED"
    FRANKFURTER_ECB = "FRANKFURTER_ECB"
    FRANKFURTER_SOURCE_PROVIDER = "FRANKFURTER_SOURCE_PROVIDER"


def resolve_source_mode(source_provider: str | None) -> tuple[FxSourceMode, str | None]:
    """Resolve source_mode and normalized source_provider key."""
    if source_provider is None or not source_provider.strip():
        return FxSourceMode.FRANKFURTER_BLENDED, None
    key = source_provider.strip().lower()
    if key == "ecb":
        return FxSourceMode.FRANKFURTER_ECB, "ecb"
    return FxSourceMode.FRANKFURTER_SOURCE_PROVIDER, key

