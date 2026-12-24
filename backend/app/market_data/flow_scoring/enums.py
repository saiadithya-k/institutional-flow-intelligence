"""Domain enums for M2.3.4 Flow Strength Scoring Engine."""

from enum import Enum


class ScoreStatus(str, Enum):
    """Eligibility and readiness status of a flow strength score."""

    READY = "READY"
    PROVISIONAL = "PROVISIONAL"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    STALE = "STALE"
    INVALID = "INVALID"
    UNSUPPORTED_PROVIDER = "UNSUPPORTED_PROVIDER"
    REBUILDING = "REBUILDING"


class StrengthBand(str, Enum):
    """Descriptive bands for buying and selling pressure (0-100)."""

    VERY_WEAK = "VERY_WEAK"
    WEAK = "WEAK"
    MODERATE = "MODERATE"
    STRONG = "STRONG"
    VERY_STRONG = "VERY_STRONG"


class ActivityIntensityBand(str, Enum):
    """Descriptive bands for direction-agnostic market activity intensity (0-100)."""

    VERY_LOW = "VERY_LOW"
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    VERY_HIGH = "VERY_HIGH"


class EvidenceConfidenceBand(str, Enum):
    """Engineering confidence bands for evidence quality (not statistical probabilities)."""

    VERY_LOW = "VERY_LOW"
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    VERY_HIGH = "VERY_HIGH"
