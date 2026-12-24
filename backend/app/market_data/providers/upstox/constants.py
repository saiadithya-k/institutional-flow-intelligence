"""Official Upstox API V2/V3 constants, feed modes, and subscription limits."""

from zoneinfo import ZoneInfo

UPSTOX_PROVIDER_CODE = "UPSTOX"
UPSTOX_REGISTRY_CODE = "upstox"
UPSTOX_DEFAULT_BASE_URL = "https://api.upstox.com"
UPSTOX_POLICY_URL = "https://upstox.com/developer/api-documentation/api-usage-policy/"
UPSTOX_ANALYTICS_TOKEN_URL = "https://upstox.com/developer/api-documentation/analytics-token/"
UPSTOX_POLICY_REVIEW_DATE = "2026-12-12"

IST_TIMEZONE = ZoneInfo("Asia/Kolkata")

# Official V3 Market Data Feed modes
UPSTOX_FEED_MODES: tuple[str, ...] = ("ltpc", "option_greeks", "full", "full_d30")

# Official normal-tier WebSocket limits (do not assume Plus limits)
UPSTOX_MAX_CONNECTIONS_PER_USER = 2
UPSTOX_MAX_LTPC_SUBSCRIPTIONS = 5000
UPSTOX_MAX_FULL_SUBSCRIPTIONS = 2000
UPSTOX_MAX_COMBINED_FULL_SUBSCRIPTIONS = 1500
UPSTOX_MAX_FULL_D30_SUBSCRIPTIONS = 50

# Historical Candle Data V3 interval categories
UPSTOX_HISTORICAL_UNITS: tuple[str, ...] = ("minutes", "hours", "days", "weeks", "months")
UPSTOX_MINUTE_INTERVAL_RANGE = (1, 300)
UPSTOX_HOUR_INTERVAL_RANGE = (1, 5)
UPSTOX_SUPPORTED_EXCHANGES: tuple[str, ...] = ("NSE", "BSE")
