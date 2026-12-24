"""Domain enums for M2.3.6 Sector & Market Aggregation Engine."""

from enum import Enum


class AggregationStatus(str, Enum):
    """Readiness and quality status of a sector or market aggregation."""

    READY = "READY"
    DEGRADED = "DEGRADED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    INVALID = "INVALID"
    UNSUPPORTED_PROVIDER = "UNSUPPORTED_PROVIDER"


class WeightingMode(str, Enum):
    """Deterministic weighting methodology used in aggregation."""

    EQUAL_WEIGHT = "EQUAL_WEIGHT"
    MARKET_CAP_CAPPED = "MARKET_CAP_CAPPED"


class BreadthClassification(str, Enum):
    """Participation breadth classification (never implies confirmed institutional investment)."""

    BROAD_BUYING = "BROAD_BUYING"
    BROAD_SELLING = "BROAD_SELLING"
    MIXED = "MIXED"
    NARROW_BUYING = "NARROW_BUYING"
    NARROW_SELLING = "NARROW_SELLING"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class EntityDirection(str, Enum):
    """Directional classification of an individual company or sector contributor."""

    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"
    NEUTRAL = "NEUTRAL"
    CONFLICTED = "CONFLICTED"


class ExclusionReason(str, Enum):
    """Explicit reason an observation was excluded from eligible aggregation denominators."""

    UNCLASSIFIED_SECTOR = "UNCLASSIFIED_SECTOR"
    MISSING_SCORE = "MISSING_SCORE"
    STALE_SCORE = "STALE_SCORE"
    INVALID_SCORE = "INVALID_SCORE"
    REBUILDING_SCORE = "REBUILDING_SCORE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    UNSUPPORTED_PROVIDER = "UNSUPPORTED_PROVIDER"
    FUTURE_LOOKAHEAD = "FUTURE_LOOKAHEAD"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    TIMEFRAME_MISMATCH = "TIMEFRAME_MISMATCH"
    MARKET_MISMATCH = "MARKET_MISMATCH"
