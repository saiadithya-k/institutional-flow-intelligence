"""FrankfurterProvider implementing ReferenceDataProvider for daily FX reference rates."""

from datetime import date
import time
from typing import Any

from app.core.config import Settings
from app.market_data.providers.frankfurter.client import FrankfurterClient
from app.market_data.providers.frankfurter.constants import (
    FRANKFURTER_PROVIDER_CODE,
    FxSourceMode,
)
from app.market_data.providers.frankfurter.schemas import (
    FrankfurterCoverage,
    FrankfurterCurrencyItem,
    FrankfurterProviderItem,
    FrankfurterRateObservation,
)
from app.market_data.providers.frankfurter.validators import (
    normalize_currency_code,
    parse_coverage,
    parse_currency_item,
    parse_provider_item,
    parse_rate_observation,
)
from app.market_data.providers.reference import ReferenceDataProvider


class FrankfurterProvider(ReferenceDataProvider):
    """Daily FX middle/reference-rate provider backed by Frankfurter v2."""

    def __init__(
        self,
        settings: Settings,
        client: FrankfurterClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client or FrankfurterClient(
            base_url=settings.FRANKFURTER_BASE_URL,
            timeout_seconds=settings.FRANKFURTER_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.FRANKFURTER_MAX_RETRIES,
        )

    @property
    def provider_code(self) -> str:
        return FRANKFURTER_PROVIDER_CODE

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider_code": FRANKFURTER_PROVIDER_CODE,
            "provider_name": "Frankfurter v2 FX Reference Rates",
            "data_type": "DAILY_REFERENCE_RATE",
            "executable_quotes": False,
            "supported_source_modes": [m.value for m in FxSourceMode],
            "is_enabled": self.settings.FRANKFURTER_ENABLED,
        }

    async def health_check(self) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            cov = await self.get_coverage()
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": FRANKFURTER_PROVIDER_CODE,
                "healthy": True,
                "latency_ms": latency_ms,
                "coverage_end_date": cov.end_date.isoformat(),
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": FRANKFURTER_PROVIDER_CODE,
                "healthy": False,
                "latency_ms": latency_ms,
                "error": str(exc),
            }

    async def get_currencies(self) -> list[FrankfurterCurrencyItem]:
        raw = await self.client.get_currencies()
        return [parse_currency_item(item) for item in raw]

    async def get_providers(self) -> list[FrankfurterProviderItem]:
        raw = await self.client.get_providers()
        return [parse_provider_item(item) for item in raw]

    async def get_coverage(self) -> FrankfurterCoverage:
        raw = await self.client.get_coverage()
        return parse_coverage(raw)

    async def get_latest_rates(
        self,
        *,
        base: str,
        quotes: list[str] | None = None,
        source_provider: str | None = None,
        expand_providers: bool = False,
    ) -> list[FrankfurterRateObservation]:
        norm_base = normalize_currency_code(base)
        norm_quotes = [normalize_currency_code(q) for q in quotes] if quotes else None
        if source_provider:
            raw = await self.client.get_provider_rates(
                provider_key=source_provider,
                base=norm_base,
                quotes=norm_quotes,
            )
        else:
            raw = await self.client.get_rates(
                base=norm_base,
                quotes=norm_quotes,
                expand_providers=expand_providers,
            )
        return [parse_rate_observation(item, source_provider=source_provider) for item in raw]

    async def get_pair_rate(
        self,
        *,
        base: str,
        quote: str,
        on_date: date | None = None,
        source_provider: str | None = None,
        expand_providers: bool = False,
    ) -> FrankfurterRateObservation | None:
        norm_base = normalize_currency_code(base)
        norm_quote = normalize_currency_code(quote)
        date_str = on_date.isoformat() if on_date else None
        if source_provider:
            items = await self.client.get_provider_rates(
                provider_key=source_provider,
                base=norm_base,
                quotes=[norm_quote],
                on_date=date_str,
            )
            if not items:
                return None
            return parse_rate_observation(items[0], source_provider=source_provider)

        raw = await self.client.get_pair_rate(
            base=norm_base,
            quote=norm_quote,
            on_date=date_str,
            expand_providers=expand_providers,
        )
        return parse_rate_observation(raw)

    async def get_historical_rates(
        self,
        *,
        base: str,
        quotes: list[str],
        from_date: date,
        to_date: date,
        source_provider: str | None = None,
        expand_providers: bool = False,
    ) -> list[FrankfurterRateObservation]:
        if from_date > to_date:
            raise ValueError("from_date must be <= to_date.")
        norm_base = normalize_currency_code(base)
        norm_quotes = [normalize_currency_code(q) for q in quotes]
        if source_provider:
            raw = await self.client.get_provider_rates(
                provider_key=source_provider,
                base=norm_base,
                quotes=norm_quotes,
                from_date=from_date.isoformat(),
                to_date=to_date.isoformat(),
            )
        else:
            raw = await self.client.get_rates(
                base=norm_base,
                quotes=norm_quotes,
                from_date=from_date.isoformat(),
                to_date=to_date.isoformat(),
                expand_providers=expand_providers,
            )
        return [parse_rate_observation(item, source_provider=source_provider) for item in raw]

