"""Domain enums for M2.3.1 Trade Flow Classification Engine."""

from enum import Enum


class AggressorSide(str, Enum):
    """Classified aggressor side of an observed trade (does not imply institutional identity)."""

    BUY_INITIATED = "BUY_INITIATED"
    SELL_INITIATED = "SELL_INITIATED"
    UNKNOWN = "UNKNOWN"


class ClassificationMethod(str, Enum):
    """Explicit provenance of how aggressor side was determined."""

    EXPLICIT_PROVIDER_SIDE = "EXPLICIT_PROVIDER_SIDE"
    QUOTE_RULE = "QUOTE_RULE"
    TICK_RULE = "TICK_RULE"
    COMBINED_INFERENCE = "COMBINED_INFERENCE"
    UNAVAILABLE = "UNAVAILABLE"


class ConfidenceCategory(str, Enum):
    """Strength of classification evidence (not probability of institutional participation)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    NONE = "NONE"


class AggregateStatus(str, Enum):
    """Lifecycle status of a time-windowed order-flow aggregate."""

    OPEN = "OPEN"
    PROVISIONAL = "PROVISIONAL"
    FINAL = "FINAL"
    REBUILDING = "REBUILDING"
    INVALID = "INVALID"


class CvdResetPolicy(str, Enum):
    """Reset policy for Cumulative Volume Delta (CVD)."""

    SESSION = "SESSION"
    CONTINUOUS = "CONTINUOUS"


class VolumeSurgeStatus(str, Enum):
    """Baseline availability status for volume surge comparisons."""

    VALID = "VALID"
    INSUFFICIENT_BASELINE = "INSUFFICIENT_BASELINE"
    ZERO_BASELINE = "ZERO_BASELINE"


class FlowTimeframe(str, Enum):
    """Supported aggregation timeframes."""

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
