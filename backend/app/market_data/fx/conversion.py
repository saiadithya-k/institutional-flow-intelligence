"""Reusable currency conversion service with as-of lookup and derived inverse provenance."""

from datetime import date, datetime, timezone
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.market_data.fx.repository import FxRepository
from app.market_data.providers.frankfurter.constants import (
    FRANKFURTER_PROVIDER_CODE,
    FxSourceMode,
)
from app.market_data.providers.frankfurter.validators import normalize_currency_code


class FxRateNotFoundError(IFIException):
    """Raised when no reference rate exists for the requested pair and date."""

    def __init__(self, base: str, quote: str, as_of_date: date) -> None:
        super().__init__(
            message=(
                f"No FX reference rate found for {base}/{quote} on or before {as_of_date.isoformat()}."
            ),
            status_code=404,
            error_code="fx_rate_not_found",
            details={
                "base_currency": base,
                "quote_currency": quote,
                "as_of_date": as_of_date.isoformat(),
            },
        )


class FxConversionResult(BaseModel):
    """Currency conversion outcome with full observation age and provenance."""

    from_currency: str
    to_currency: str
    amount: Decimal
    converted_amount: Decimal
    reference_rate: Decimal
    rate_date: date
    requested_date: date
    observation_age_days: int
    provider_code: str
    source_mode: FxSourceMode
    source_provider: str | None = None
    is_derived_inverse: bool = False
    original_pair: str | None = None
    original_rate: Decimal | None = None
    is_executable_quote: bool = False
    data_type: str = "DAILY_REFERENCE_RATE"


class FxConversionService:
    """Converts amounts using stored daily reference rates (never executable FX quotes)."""

    def __init__(self, session: AsyncSession) -> None:
        self.repo = FxRepository(session)

    async def convert(
        self,
        *,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        as_of_date: date | None = None,
        source_mode: FxSourceMode = FxSourceMode.FRANKFURTER_BLENDED,
        allow_derived_inverse: bool = True,
    ) -> FxConversionResult:
        base = normalize_currency_code(from_currency)
        quote = normalize_currency_code(to_currency)
        target_date = as_of_date or datetime.now(timezone.utc).date()

        if base == quote:
            return FxConversionResult(
                from_currency=base,
                to_currency=quote,
                amount=amount,
                converted_amount=amount,
                reference_rate=Decimal("1"),
                rate_date=target_date,
                requested_date=target_date,
                observation_age_days=0,
                provider_code=FRANKFURTER_PROVIDER_CODE,
                source_mode=source_mode,
                is_derived_inverse=False,
            )

        direct = await self.repo.get_rate_as_of(
            base_currency=base,
            quote_currency=quote,
            as_of_date=target_date,
            source_mode=source_mode,
        )
        if direct is not None:
            age_days = max(0, (target_date - direct.rate_date).days)
            return FxConversionResult(
                from_currency=base,
                to_currency=quote,
                amount=amount,
                converted_amount=(amount * direct.rate).quantize(Decimal("0.00000001")),
                reference_rate=direct.rate,
                rate_date=direct.rate_date,
                requested_date=target_date,
                observation_age_days=age_days,
                provider_code=direct.provider_code,
                source_mode=FxSourceMode(direct.source_mode),
                source_provider=direct.source_provider,
                is_derived_inverse=False,
            )

        if allow_derived_inverse:
            reverse = await self.repo.get_rate_as_of(
                base_currency=quote,
                quote_currency=base,
                as_of_date=target_date,
                source_mode=source_mode,
            )
            if reverse is not None and reverse.rate > 0:
                inverse_rate = (Decimal("1") / reverse.rate).quantize(Decimal("0.0000000001"))
                age_days = max(0, (target_date - reverse.rate_date).days)
                return FxConversionResult(
                    from_currency=base,
                    to_currency=quote,
                    amount=amount,
                    converted_amount=(amount * inverse_rate).quantize(Decimal("0.00000001")),
                    reference_rate=inverse_rate,
                    rate_date=reverse.rate_date,
                    requested_date=target_date,
                    observation_age_days=age_days,
                    provider_code=reverse.provider_code,
                    source_mode=FxSourceMode(reverse.source_mode),
                    source_provider=reverse.source_provider,
                    is_derived_inverse=True,
                    original_pair=f"{quote}/{base}",
                    original_rate=reverse.rate,
                )

        raise FxRateNotFoundError(base, quote, target_date)

