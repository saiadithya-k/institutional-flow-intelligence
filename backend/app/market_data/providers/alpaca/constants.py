"""Alpaca Market Data API v2 constants and Basic plan limits."""

ALPACA_PROVIDER_CODE = "alpaca"
ALPACA_BASIC_FEED = "iex"
ALPACA_BASIC_MAX_HISTORICAL_RPM = 200
ALPACA_BASIC_MAX_WS_SYMBOLS = 30
ALPACA_BASIC_DELAY_MINUTES = 15

SUPPORTED_ALPACA_TIMEFRAMES: dict[str, str] = {
    "1m": "1Min",
    "5m": "5Min",
    "15m": "15Min",
    "30m": "30Min",
    "1h": "1Hour",
    "4h": "4Hour",
    "1d": "1Day",
}
