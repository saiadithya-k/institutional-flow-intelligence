"""Validation and parsing helpers for FRED series metadata and observations."""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.market_data.providers.fred.schemas import (
    FredObservationItem,
    FredSeriesMetadata,
)

_SERIES_ID_RE = re.compile(r"^[A-Z0-9_.\-]{1,64}$")


class MacroValidationError(ValueError):
    """Raised when macroeconomic series or observation payloads fail validation."""


def normalize_series_id(raw: str) -> str:
    """Validate and normalize a FRED series_id."""
    cleaned = raw.strip().upper()
    if not _SERIES_ID_RE.match(cleaned):
        raise MacroValidationError(f"Invalid FRED series_id: '{raw}'.")
    return cleaned


def _parse_optional_date(raw: Any, field_name: str) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        raise MacroValidationError(f"Invalid date '{field_name}': {raw!r}") from exc


def _parse_fred_last_updated(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    # FRED returns timestamps like "2026-12-09 15:11:02-06"
    if re.match(r".*[+-]\d{2}$", text):
        text = text + ":00"
    try:
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_fred_series(raw: dict[str, Any]) -> FredSeriesMetadata:
    """Validate and parse a FRED series metadata object."""
    series_id = normalize_series_id(str(raw.get("id", "")))
    title = str(raw.get("title") or "").strip()
    if not title:
        raise MacroValidationError(f"Missing title for FRED series '{series_id}'.")
    return FredSeriesMetadata(
        series_id=series_id,
        title=title,
        observation_start=_parse_optional_date(raw.get("observation_start"), "observation_start"),
        observation_end=_parse_optional_date(raw.get("observation_end"), "observation_end"),
        frequency=str(raw.get("frequency") or "Unknown"),
        frequency_short=str(raw.get("frequency_short") or "U"),
        units=str(raw.get("units") or "Unknown"),
        units_short=str(raw.get("units_short") or "U"),
        seasonal_adjustment=str(raw.get("seasonal_adjustment") or "Unknown"),
        seasonal_adjustment_short=str(raw.get("seasonal_adjustment_short") or "U"),
        popularity=int(raw["popularity"]) if raw.get("popularity") is not None else None,
        last_updated=_parse_fred_last_updated(raw.get("last_updated")),
        notes=raw.get("notes"),
        raw_metadata=raw,
    )


def parse_fred_observation(
    raw: dict[str, Any],
    *,
    series_id: str,
    default_realtime_start: date,
    default_realtime_end: date,
) -> FredObservationItem:
    """Validate and parse a FRED observation, preserving '.' as missing (never 0)."""
    obs_date = _parse_optional_date(raw.get("date"), "date")
    if obs_date is None:
        raise MacroValidationError("Missing observation 'date'.")

    rt_start = _parse_optional_date(raw.get("realtime_start"), "realtime_start") or default_realtime_start
    rt_end = _parse_optional_date(raw.get("realtime_end"), "realtime_end") or default_realtime_end

    raw_val = raw.get("value")
    if raw_val is None or str(raw_val).strip() == ".":
        return FredObservationItem(
            series_id=series_id,
            observation_date=obs_date,
            value=None,
            is_missing=True,
            realtime_start=rt_start,
            realtime_end=rt_end,
            raw_metadata=raw,
        )

    try:
        dec = Decimal(str(raw_val).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MacroValidationError(
            f"Invalid numeric observation value for {series_id}@{obs_date}: {raw_val!r}"
        ) from exc
    if not dec.is_finite():
        raise MacroValidationError(
            f"Non-finite observation value for {series_id}@{obs_date}: {raw_val!r}"
        )

    return FredObservationItem(
        series_id=series_id,
        observation_date=obs_date,
        value=dec,
        is_missing=False,
        realtime_start=rt_start,
        realtime_end=rt_end,
        raw_metadata=raw,
    )

