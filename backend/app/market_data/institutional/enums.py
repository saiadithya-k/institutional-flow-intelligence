"""Domain enums for M2.3.3 Institutional Activity Detection Engine."""

from enum import Enum


class CandidateType(str, Enum):
    """Types of unusual activity candidates (never confirmed institutional identity)."""

    INSTITUTIONAL_ACTIVITY_CANDIDATE = "INSTITUTIONAL_ACTIVITY_CANDIDATE"
    VOLUME_ANOMALY = "VOLUME_ANOMALY"
    VALUE_ANOMALY = "VALUE_ANOMALY"
    SUSTAINED_FLOW = "SUSTAINED_FLOW"
    LARGE_TRADE_ACTIVITY = "LARGE_TRADE_ACTIVITY"
    REPEATED_ACTIVITY = "REPEATED_ACTIVITY"
    PRICE_FLOW_DIVERGENCE = "PRICE_FLOW_DIVERGENCE"
    POSSIBLE_ACCUMULATION = "POSSIBLE_ACCUMULATION"
    POSSIBLE_DISTRIBUTION = "POSSIBLE_DISTRIBUTION"


class DetectionDirection(str, Enum):
    """Directional bias of detected activity evidence."""

    BUY_SIDE = "BUY_SIDE"
    SELL_SIDE = "SELL_SIDE"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"


class DetectorStatus(str, Enum):
    """Execution outcome of an individual rule-based detector."""

    TRIGGERED = "TRIGGERED"
    NOT_TRIGGERED = "NOT_TRIGGERED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    UNSUPPORTED = "UNSUPPORTED"


class DetectionConfidenceCategory(str, Enum):
    """Strength of detection evidence (not probability of institutional trader identity)."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INSUFFICIENT = "INSUFFICIENT"


class CandidateLifecycleStatus(str, Enum):
    """Lifecycle states for deduplicated institutional activity candidates."""

    DETECTED = "DETECTED"
    ACTIVE = "ACTIVE"
    STRENGTHENING = "STRENGTHENING"
    WEAKENING = "WEAKENING"
    RESOLVED = "RESOLVED"
    INVALIDATED = "INVALIDATED"


class DivergenceCategory(str, Enum):
    """Price vs. classified order-flow divergence patterns."""

    FALLING_PRICE_POSITIVE_FLOW = "FALLING_PRICE_POSITIVE_FLOW"
    RISING_PRICE_NEGATIVE_FLOW = "RISING_PRICE_NEGATIVE_FLOW"
    FLAT_PRICE_DIRECTIONAL_FLOW = "FLAT_PRICE_DIRECTIONAL_FLOW"
    NONE = "NONE"


class AccumulationPattern(str, Enum):
    """Research hypothesis labels for multi-evidence accumulation/distribution."""

    POSSIBLE_ACCUMULATION = "POSSIBLE_ACCUMULATION"
    POSSIBLE_DISTRIBUTION = "POSSIBLE_DISTRIBUTION"
    NO_CLEAR_PATTERN = "NO_CLEAR_PATTERN"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
