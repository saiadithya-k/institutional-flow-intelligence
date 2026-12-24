"""Domain enums for M2.3.5 Multi-Timeframe Confirmation Engine."""

from enum import Enum


class TimeframeGroup(str, Enum):
    """Canonical timeframe horizons."""

    SHORT_TERM = "SHORT_TERM"
    MEDIUM_TERM = "MEDIUM_TERM"
    LONG_TERM = "LONG_TERM"


class TimeframeDirection(str, Enum):
    """Derived directional classification for a single timeframe."""

    BUY = "BUY"
    SELL = "SELL"
    NEUTRAL = "NEUTRAL"
    CONFLICTED = "CONFLICTED"
    UNKNOWN = "UNKNOWN"


class TimeframeEligibility(str, Enum):
    """Alignment and eligibility status of a timeframe observation."""

    ELIGIBLE = "ELIGIBLE"
    MISSING = "MISSING"
    UNSUPPORTED = "UNSUPPORTED"
    STALE = "STALE"
    INVALID = "INVALID"
    REBUILDING = "REBUILDING"
    FUTURE_LOOKAHEAD = "FUTURE_LOOKAHEAD"
    INCOMPATIBLE_WINDOW = "INCOMPATIBLE_WINDOW"
    SESSION_CLOSED_OR_HOLIDAY = "SESSION_CLOSED_OR_HOLIDAY"


class ConfirmationCategory(str, Enum):
    """Overall multi-timeframe confirmation classification (never trading advice)."""

    STRONG_BUY_CONFIRMATION = "STRONG_BUY_CONFIRMATION"
    MODERATE_BUY_CONFIRMATION = "MODERATE_BUY_CONFIRMATION"
    WEAK_BUY_CONFIRMATION = "WEAK_BUY_CONFIRMATION"
    STRONG_SELL_CONFIRMATION = "STRONG_SELL_CONFIRMATION"
    MODERATE_SELL_CONFIRMATION = "MODERATE_SELL_CONFIRMATION"
    WEAK_SELL_CONFIRMATION = "WEAK_SELL_CONFIRMATION"
    MIXED_OR_CONFLICTED = "MIXED_OR_CONFLICTED"
    NEUTRAL = "NEUTRAL"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    UNSUPPORTED_PROVIDER = "UNSUPPORTED_PROVIDER"
    STALE = "STALE"
    INVALID = "INVALID"


class ConfirmationLifecycleStatus(str, Enum):
    """Temporal persistence lifecycle states for confirmation records."""

    DETECTED = "DETECTED"
    DEVELOPING = "DEVELOPING"
    CONFIRMED = "CONFIRMED"
    STRENGTHENING = "STRENGTHENING"
    WEAKENING = "WEAKENING"
    CONFLICTED = "CONFLICTED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


class ConflictType(str, Enum):
    """Explicitly detected cross-timeframe or internal score conflicts."""

    SHORT_BUY_VS_LONG_SELL = "SHORT_BUY_VS_LONG_SELL"
    SHORT_SELL_VS_LONG_BUY = "SHORT_SELL_VS_LONG_BUY"
    ISOLATED_1M_SPIKE = "ISOLATED_1M_SPIKE"
    STRENGTH_UP_CONFIDENCE_DOWN = "STRENGTH_UP_CONFIDENCE_DOWN"
    HIGH_ACTIVITY_NEUTRAL_DIRECTION = "HIGH_ACTIVITY_NEUTRAL_DIRECTION"
    INVALID_OR_STALE_HIGH_BIAS = "INVALID_OR_STALE_HIGH_BIAS"
    CONTRADICTORY_TIMEFRAMES = "CONTRADICTORY_TIMEFRAMES"


class ConflictSeverity(str, Enum):
    """Severity of a detected timeframe conflict."""

    LOW = "LOW"
    MODERATE = "MODERATE"
    SEVERE = "SEVERE"
