"""Strongly typed domain enumerations for markets, asset classes, and statuses."""

from enum import Enum


class Market(str, Enum):
    """Supported market jurisdictions / asset universes."""

    INDIA = "INDIA"
    UNITED_STATES = "UNITED_STATES"
    CRYPTO = "CRYPTO"


class AssetClass(str, Enum):
    """Supported tradable instrument asset classes."""

    EQUITY = "EQUITY"
    ETF = "ETF"
    INDEX = "INDEX"
    CRYPTO_SPOT = "CRYPTO_SPOT"
    CRYPTO_PERPETUAL = "CRYPTO_PERPETUAL"
    CRYPTO_FUTURE = "CRYPTO_FUTURE"


class InstrumentStatus(str, Enum):
    """Lifecycle status of an instrument on its listing exchange."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    DELISTED = "DELISTED"
    SUSPENDED = "SUSPENDED"
    UNKNOWN = "UNKNOWN"


class DiscoveryRunStatus(str, Enum):
    """Execution status of an instrument discovery synchronization run."""

    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL_FAILURE = "PARTIAL_FAILURE"
    FAILED = "FAILED"

