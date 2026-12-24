"""Official Binance Spot API constants and documented limits."""

BINANCE_PROVIDER_CODE = "binance_spot"
BINANCE_EXCHANGE_CODE = "BINANCE"

SUPPORTED_KLINE_INTERVALS: tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h", "1d")

INTERVAL_MILLISECONDS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}

# Official Binance Spot REST limits
MAX_KLINES_PER_REQUEST = 1000
MAX_TRADES_PER_REQUEST = 1000
MAX_AGG_TRADES_PER_REQUEST = 1000
MAX_DEPTH_LIMIT = 5000

# Official Binance Spot WebSocket operational limits
WS_MAX_CONNECTION_LIFETIME_SECONDS = 24 * 60 * 60  # 24 hours
WS_PROACTIVE_RECONNECT_SECONDS = 23 * 60 * 60      # Reconnect before 24h cutoff
WS_MAX_STREAMS_PER_CONNECTION = 1024
WS_MAX_INCOMING_MESSAGES_PER_SECOND = 5

