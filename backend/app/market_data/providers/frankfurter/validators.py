"""Validation and parsing helpers for Frankfurter v2 FX reference-data payloads."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.market_data.providers.frankfurter.constants import (
    FxSourceMode,
    resolve_source_mode,
)
from app.market_data.providers.frankfurter.schemas import (
    ContributingProviderRate,
    FrankfurterCoverage,
    FrankfurterCurrencyItem,
    FrankfurterProviderItem,
    FrankfurterRateObservation,
)

_CURRENCY_RE = re.compile(r"^[A-Z0-9]{2,16}$")


class FxValidationError(ValueError):
    """Raised when FX reference-data payload fails validation."""


def normalize_currency_code(raw: str) -> str:
    """Validate and normalize an ISO/catalogue currency code."""
    cleaned = raw.strip().upper()
    if not _CURRENCY_RE.match(cleaned):
        raise FxValidationError(f"Invalid currency code: '{raw}'.")
    return cleaned


def _to_positive_decimal(value: Any, field_name: str) -> Decimal:
    if value is None or value == "":
        raise FxValidationError(f"Missing numeric field '{field_name}'.")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise FxValidationError(f"Invalid numeric value for '{field_name}': {value!r}") from exc
    if not dec.is_finite() or dec <= 0:
        raise FxValidationError(f"Rate '{field_name}' must be positive and finite: {value!r}")
    return dec


def _parse_date(value: Any, field_name: str) -> date:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise FxValidationError(f"Missing or invalid date '{field_name}': {value!r}")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise FxValidationError(f"Invalid ISO date '{field_name}': {value!r}") from exc


def parse_currency_item(raw: dict[str, Any]) -> FrankfurterCurrencyItem:
    """Validate and parse one entry from GET /v2/currencies."""
    iso_code = normalize_currency_code(str(raw.get("iso_code", "")))
    name = str(raw.get("name") or "").strip()
    if not name:
        raise FxValidationError(f"Missing currency name for '{iso_code}'.")
    return FrankfurterCurrencyItem(
        iso_code=iso_code,
        name=name,
        symbol=str(raw["symbol"]).strip() if raw.get("symbol") is not None else None,
        iso_numeric=int(raw["iso_numeric"]) if raw.get("iso_numeric") is not None else None,
        currency_type=str(raw["type"]).strip() if raw.get("type") is not None else None,
        start_date=_parse_date(raw["start_date"], "start_date") if raw.get("start_date") else None,
        end_date=_parse_date(raw["end_date"], "end_date") if raw.get("end_date") else None,
        raw_metadata=raw,
    )


def parse_provider_item(raw: dict[str, Any]) -> FrankfurterProviderItem:
    """Validate and parse one entry from GET /v2/providers."""
    key = str(raw.get("key") or "").strip()
    name = str(raw.get("name") or "").strip()
    if not key or not name:
        raise FxValidationError("Provider entry must include non-empty 'key' and 'name'.")
    return FrankfurterProviderItem(
        key=key,
        name=name,
        country_code=raw.get("country_code"),
        rate_type=raw.get("rate_type"),
        pivot_currency=raw.get("pivot_currency"),
        data_url=raw.get("data_url"),
        terms_url=raw.get("terms_url"),
        start_date=_parse_date(raw["start_date"], "start_date") if raw.get("start_date") else None,
        end_date=_parse_date(raw["end_date"], "end_date") if raw.get("end_date") else None,
    )


def parse_rate_observation(
    raw: dict[str, Any],
    *,
    source_provider: str | None = None,
) -> FrankfurterRateObservation:
    """Validate and parse a Frankfurter v2 rate object."""
    base = normalize_currency_code(str(raw.get("base", "")))
    quote = normalize_currency_code(str(raw.get("quote", "")))
    if base == quote:
        raise FxValidationError(f"Base and quote currency must differ: {base}/{quote}")

    rate_date = _parse_date(raw.get("date"), "date")
    rate_val = _to_positive_decimal(raw.get("rate"), "rate")
    mode, normalized_provider = resolve_source_mode(source_provider)

    contributing: list[ContributingProviderRate] = []
    if isinstance(raw.get("providers"), list):
        for p in raw["providers"]:
            if not isinstance(p, dict) or not p.get("key"):
                raise FxValidationError("Invalid provider attribution entry.")
            contributing.append(
                ContributingProviderRate(
                    key=str(p["key"]).strip(),
                    observation_date=_parse_date(p["date"], "provider.date")
                    if p.get("date")
                    else None,
                    rate=_to_positive_decimal(p.get("rate"), "provider.rate"),
                    excluded=bool(p.get("excluded", False)),
                )
            )

    source_obs_date = rate_date if mode != FxSourceMode.FRANKFURTER_BLENDED else None
    return FrankfurterRateObservation(
        base_currency=base,
        quote_currency=quote,
        rate_date=rate_date,
        rate=rate_val,
        source_mode=mode,
        source_provider=normalized_provider,
        source_observation_date=source_obs_date,
        contributing_providers=contributing,
        raw_metadata=raw,
    )


def parse_coverage(raw: dict[str, Any]) -> FrankfurterCoverage:
    """Validate and parse GET /v2/coverage."""
    return FrankfurterCoverage(
        base=normalize_currency_code(str(raw.get("base", ""))),
        quotes=raw.get("quotes"),
        providers=raw.get("providers"),
        start_date=_parse_date(raw.get("start_date"), "start_date"),
        end_date=_parse_date(raw.get("end_date"), "end_date"),
    )

