"""Exchange-calendar and continuous/session-based window resolver."""

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from app.market_data.flow.windows import compute_window_bounds
from app.market_data.quality.enums import MarketSessionState
from app.market_data.quality.session_validator import IndianMarketSessionValidator

US_EASTERN_TZ = ZoneInfo("America/New_York")


class MarketCalendarResolver:
    """Resolves UTC window bounds and exchange session validity for INDIA, US, and CRYPTO."""

    def __init__(self, indian_validator: IndianMarketSessionValidator | None = None) -> None:
        self.indian_validator = indian_validator or IndianMarketSessionValidator()

    def get_window_bounds(
        self,
        *,
        event_timestamp_utc: datetime,
        timeframe: str,
        market: str,
    ) -> tuple[datetime, datetime]:
        return compute_window_bounds(event_timestamp_utc, timeframe, market=market)

    def is_session_tradable(
        self,
        *,
        market: str,
        exchange: str,
        timestamp_utc: datetime,
        require_verified_indian_calendar: bool = False,
    ) -> tuple[bool, str]:
        ts = (
            timestamp_utc.replace(tzinfo=timezone.utc)
            if timestamp_utc.tzinfo is None
            else timestamp_utc.astimezone(timezone.utc)
        )
        mkt = market.strip().upper()
        ex = exchange.strip().upper()

        if mkt == "CRYPTO":
            return True, "CRYPTO continuous 24/7 UTC market."

        if mkt == "INDIA" or ex in ("NSE", "BSE"):
            seg = f"{ex}_EQ" if ex in ("NSE", "BSE") else "NSE_EQ"
            state, reason = self.indian_validator.get_session_state(
                segment=seg,
                timestamp_utc=ts,
                require_verified_calendar=require_verified_indian_calendar,
            )
            ok = state in (
                MarketSessionState.NORMAL_OPEN,
                MarketSessionState.PRE_OPEN,
                MarketSessionState.CLOSING,
                MarketSessionState.SPECIAL_SESSION,
            )
            return ok, reason

        if mkt == "UNITED_STATES":
            dt_et = ts.astimezone(US_EASTERN_TZ)
            if dt_et.weekday() >= 5:
                return False, "US market closed (weekend)."
            t_et = dt_et.time()
            if time(9, 30) <= t_et < time(16, 0):
                return True, "US regular trading session (America/New_York)."
            return False, "US market outside regular session hours."

        return True, f"Generic market '{mkt}' UTC session."
