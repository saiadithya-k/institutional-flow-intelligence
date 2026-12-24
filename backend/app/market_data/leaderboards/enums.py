"""Domain enums for M2.3.7 Institutional Flow Leaderboard & Ranking Engine."""

from enum import Enum


class CompanyLeaderboardCategory(str, Enum):
    """Supported company-level leaderboard categories."""

    TOP_BUYING = "TOP_BUYING"
    TOP_SELLING = "TOP_SELLING"
    TOP_ACTIVITY = "TOP_ACTIVITY"
    STRONGEST_CONFIRMATION = "STRONGEST_CONFIRMATION"
    STRENGTHENING = "STRENGTHENING"
    WEAKENING = "WEAKENING"
    CONFLICTED = "CONFLICTED"
    HIGH_ACTIVITY_LOW_CONFIDENCE = "HIGH_ACTIVITY_LOW_CONFIDENCE"


class SectorLeaderboardCategory(str, Enum):
    """Supported sector-level leaderboard categories."""

    TOP_BUYING_SECTORS = "TOP_BUYING_SECTORS"
    TOP_SELLING_SECTORS = "TOP_SELLING_SECTORS"
    TOP_ACTIVITY_SECTORS = "TOP_ACTIVITY_SECTORS"
    BROADEST_BUYING_PARTICIPATION = "BROADEST_BUYING_PARTICIPATION"
    BROADEST_SELLING_PARTICIPATION = "BROADEST_SELLING_PARTICIPATION"
    STRONGEST_SECTOR_CONFIRMATION = "STRONGEST_SECTOR_CONFIRMATION"
    SECTOR_VS_MARKET_CONFLICT = "SECTOR_VS_MARKET_CONFLICT"


class SnapshotStatus(str, Enum):
    """Readiness status of a generated leaderboard snapshot."""

    READY = "READY"
    DEGRADED = "DEGRADED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class MovementStatus(str, Enum):
    """Rank movement classification relative to prior snapshot."""

    NEW_ENTRY = "NEW_ENTRY"
    MOVED_UP = "MOVED_UP"
    MOVED_DOWN = "MOVED_DOWN"
    UNCHANGED = "UNCHANGED"
    UNKNOWN = "UNKNOWN"
