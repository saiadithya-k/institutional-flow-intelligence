"""Enums for Institutional Activity Surveillance."""

from enum import StrEnum


class AlertLifecycleState(StrEnum):
    """Strict 6-state lifecycle for persistent surveillance alerts."""

    DETECTED = "DETECTED"
    VALIDATING = "VALIDATING"
    CONFIRMED = "CONFIRMED"
    ACTIVE = "ACTIVE"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class SurveillanceDirection(StrEnum):
    """Directional classification preserving BUY / SELL / UNKNOWN parity."""

    BUY = "BUY"
    SELL = "SELL"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"


class AlertSeverity(StrEnum):
    """Deterministic alert severity levels."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ProvenanceKind(StrEnum):
    """Distinguishes verified execution vs inferred vs delayed vs synthetic vs unavailable."""

    VERIFIED_EXECUTION = "VERIFIED_EXECUTION"
    INFERRED_ACTIVITY = "INFERRED_ACTIVITY"
    DELAYED = "DELAYED"
    SYNTHETIC = "SYNTHETIC"
    UNAVAILABLE = "UNAVAILABLE"


class PolicyCategory(StrEnum):
    """Configurable surveillance alert rule categories."""

    UNUSUAL_BUYING_ACTIVITY = "UNUSUAL_BUYING_ACTIVITY"
    UNUSUAL_SELLING_ACTIVITY = "UNUSUAL_SELLING_ACTIVITY"
    INCREASING_FLOW_STRENGTH = "INCREASING_FLOW_STRENGTH"
    PERSISTENT_BUYING_ACTIVITY = "PERSISTENT_BUYING_ACTIVITY"
    PERSISTENT_SELLING_ACTIVITY = "PERSISTENT_SELLING_ACTIVITY"
    MULTI_TIMEFRAME_CONFIRMATION = "MULTI_TIMEFRAME_CONFIRMATION"
    SUDDEN_ACTIVITY_DETERIORATION = "SUDDEN_ACTIVITY_DETERIORATION"
    WATCHLIST_STOCK_ACTIVITY = "WATCHLIST_STOCK_ACTIVITY"


class SurveillanceHealthStatus(StrEnum):
    """Overall surveillance engine operational state."""

    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    PARTIAL_COVERAGE = "PARTIAL_COVERAGE"
    IDLE = "IDLE"


class FeedEventKind(StrEnum):
    """Categories for the chronological Live Surveillance Feed."""

    NEW_BUYING = "NEW_BUYING"
    NEW_SELLING = "NEW_SELLING"
    INCREASING_ACTIVITY = "INCREASING_ACTIVITY"
    MTF_CONFIRMATION = "MTF_CONFIRMATION"
    PERSISTENT_SIGNAL = "PERSISTENT_SIGNAL"
    RESOLVED_ACTIVITY = "RESOLVED_ACTIVITY"
    WATCHLIST_ACTIVITY = "WATCHLIST_ACTIVITY"
