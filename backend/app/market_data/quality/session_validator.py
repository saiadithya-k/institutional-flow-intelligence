"""Indian market-session calendar & segment schedule validator (Asia/Kolkata)."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone

from app.market_data.providers.upstox.constants import IST_TIMEZONE
from app.market_data.quality.enums import MarketSessionState


@dataclass(frozen=True)
class SegmentWindow:
    """Trading session hours (IST) for an exchange segment."""

    exchange_code: str
    segment: str
    pre_open_start: time | None
    pre_open_end: time | None
    normal_open: time
    normal_close: time
    closing_end: time | None


_DEFAULT_SEGMENT_WINDOWS: dict[str, SegmentWindow] = {
    "NSE_EQ": SegmentWindow(
        exchange_code="NSE",
        segment="NSE_EQ",
        pre_open_start=time(9, 0),
        pre_open_end=time(9, 8),
        normal_open=time(9, 15),
        normal_close=time(15, 30),
        closing_end=time(16, 0),
    ),
    "NSE_INDEX": SegmentWindow(
        exchange_code="NSE",
        segment="NSE_INDEX",
        pre_open_start=None,
        pre_open_end=None,
        normal_open=time(9, 15),
        normal_close=time(15, 30),
        closing_end=time(16, 0),
    ),
    "NSE_FO": SegmentWindow(
        exchange_code="NSE",
        segment="NSE_FO",
        pre_open_start=None,
        pre_open_end=None,
        normal_open=time(9, 15),
        normal_close=time(15, 30),
        closing_end=None,
    ),
    "BSE_EQ": SegmentWindow(
        exchange_code="BSE",
        segment="BSE_EQ",
        pre_open_start=time(9, 0),
        pre_open_end=time(9, 8),
        normal_open=time(9, 15),
        normal_close=time(15, 30),
        closing_end=time(16, 0),
    ),
    "BSE_INDEX": SegmentWindow(
        exchange_code="BSE",
        segment="BSE_INDEX",
        pre_open_start=None,
        pre_open_end=None,
        normal_open=time(9, 15),
        normal_close=time(15, 30),
        closing_end=time(16, 0),
    ),
}


@dataclass(frozen=True)
class SpecialSession:
    """Explicitly registered special trading session (e.g. Muhurat or budget day)."""

    exchange_code: str
    segment: str
    session_date: date
    start_ist: time
    end_ist: time
    label: str


class IndianMarketSessionValidator:
    """Session-aware validator for NSE/BSE segments with explicit holiday/special-session support."""

    def __init__(self) -> None:
        self._windows = dict(_DEFAULT_SEGMENT_WINDOWS)
        self._holidays: dict[tuple[str, date], str] = {}
        self._special_sessions: dict[tuple[str, date], SpecialSession] = {}
        self._verified_years: set[int] = set()

    def register_verified_year(self, year: int, holidays: dict[date, str], exchange_code: str = "NSE") -> None:
        """Register an exchange holiday calendar for a specific year."""
        ex = exchange_code.strip().upper()
        self._verified_years.add(year)
        for d, name in holidays.items():
            self._holidays[(ex, d)] = name

    def register_special_session(self, special: SpecialSession) -> None:
        """Register a special trading session such as Muhurat trading."""
        self._special_sessions[(special.segment.upper(), special.session_date)] = special

    def get_session_state(
        self,
        *,
        segment: str,
        timestamp_utc: datetime,
        require_verified_calendar: bool = False,
    ) -> tuple[MarketSessionState, str]:
        """Return (MarketSessionState, reason) in Asia/Kolkata for the given UTC timestamp."""
        seg = segment.strip().upper()
        window = self._windows.get(seg)
        if window is None:
            return MarketSessionState.UNKNOWN, f"Unsupported or unverified segment '{seg}'."

        dt_utc = timestamp_utc if timestamp_utc.tzinfo else timestamp_utc.replace(tzinfo=timezone.utc)
        dt_ist = dt_utc.astimezone(IST_TIMEZONE)
        local_date = dt_ist.date()
        local_time = dt_ist.time()

        special = self._special_sessions.get((seg, local_date))
        if special is not None:
            if special.start_ist <= local_time <= special.end_ist:
                return MarketSessionState.SPECIAL_SESSION, f"Special session active: {special.label}"
            return MarketSessionState.CLOSED, f"Outside special session hours ({special.label})."

        if (window.exchange_code, local_date) in self._holidays:
            return MarketSessionState.HOLIDAY, f"Exchange holiday: {self._holidays[(window.exchange_code, local_date)]}"

        if require_verified_calendar and local_date.year not in self._verified_years:
            return (
                MarketSessionState.UNKNOWN,
                f"Holiday calendar for {window.exchange_code} {local_date.year} is not verified.",
            )

        if dt_ist.weekday() >= 5:
            return MarketSessionState.CLOSED, "Weekend (exchange closed)."

        if window.pre_open_start and window.pre_open_end:
            if window.pre_open_start <= local_time < window.pre_open_end:
                return MarketSessionState.PRE_OPEN, f"{seg} pre-open session."

        if window.normal_open <= local_time < window.normal_close:
            return MarketSessionState.NORMAL_OPEN, f"{seg} normal trading session."

        if window.closing_end and window.normal_close <= local_time < window.closing_end:
            return MarketSessionState.CLOSING, f"{seg} closing session."

        return MarketSessionState.CLOSED, f"{seg} outside trading hours."
