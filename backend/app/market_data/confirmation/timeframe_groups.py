"""Canonical timeframe grouping and duration helpers for M2.3.5."""

from app.market_data.confirmation.enums import TimeframeGroup

SUPPORTED_TIMEFRAMES: tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h", "1d")

TIMEFRAME_GROUPS: dict[TimeframeGroup, tuple[str, ...]] = {
    TimeframeGroup.SHORT_TERM: ("1m", "5m"),
    TimeframeGroup.MEDIUM_TERM: ("15m", "1h"),
    TimeframeGroup.LONG_TERM: ("4h", "1d"),
}

TIMEFRAME_TO_GROUP: dict[str, TimeframeGroup] = {
    tf: grp for grp, tfs in TIMEFRAME_GROUPS.items() for tf in tfs
}

TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}

# Correlation discount per horizon group so nested windows (e.g. 1m inside 5m)
# cannot create artificial certainty when only one horizon group is populated.
GROUP_WEIGHTS: dict[TimeframeGroup, float] = {
    TimeframeGroup.SHORT_TERM: 0.25,
    TimeframeGroup.MEDIUM_TERM: 0.35,
    TimeframeGroup.LONG_TERM: 0.40,
}
