"""Twelve Data API constants, intervals, and documented Basic plan limits."""

TWELVE_DATA_PROVIDER_CODE = "twelve_data"
TWELVE_DATA_DEFAULT_FEED = "twelve_data"

SUPPORTED_INTERVALS: dict[str, str] = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "1h",
    "4h": "4h",
    "1d": "1day",
}

ENDPOINT_CREDIT_COSTS: dict[str, int] = {
    "/time_series": 1,
    "/price": 1,
    "/quote": 1,
    "/exchange": 1,
    "/symbol_search": 1,
    "/stocks": 1,
    "/forex_pairs": 1,
    "/api_usage": 0,
}

BASIC_DAILY_CREDIT_LIMIT = 800
