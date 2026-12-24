"""UpstoxProvider implementing MarketDataProvider for single-user personal research."""

from datetime import datetime, timezone

from app.core.config import Settings
from app.market_data.domain.enums import AssetClass, InstrumentStatus, Market
from app.market_data.providers.base import MarketDataProvider
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryPage,
    InstrumentDiscoveryRequest,
    InstrumentMetadataRequest,
    ProviderCapability,
    ProviderHealthInfo,
)
from app.market_data.providers.upstox.client import UpstoxClient
from app.market_data.providers.upstox.constants import (
    UPSTOX_FEED_MODES,
    UPSTOX_POLICY_URL,
    UPSTOX_REGISTRY_CODE,
    UPSTOX_SUPPORTED_EXCHANGES,
)


class UpstoxProvider(MarketDataProvider):
    """Provider-independent Upstox adapter for personal Indian equities research."""

    def __init__(
        self,
        *,
        settings: Settings,
        client: UpstoxClient | None = None,
    ) -> None:
        self.settings = settings
        token = (
            settings.UPSTOX_ANALYTICS_TOKEN.get_secret_value()
            if settings.UPSTOX_ANALYTICS_TOKEN
            else None
        )
        self.client = client or UpstoxClient(
            base_url=settings.UPSTOX_API_BASE_URL,
            analytics_token=token,
            timeout_seconds=settings.UPSTOX_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.UPSTOX_MAX_RETRIES,
        )
        self._instrument_catalogue: dict[str, DiscoveredInstrumentRecord] = {}

    @property
    def provider_code(self) -> str:
        return UPSTOX_REGISTRY_CODE

    def capabilities(self) -> ProviderCapability:
        return ProviderCapability(
            provider_code=UPSTOX_REGISTRY_CODE,
            provider_name="Upstox Personal Research (Analytics Token V3)",
            supported_markets=[Market.INDIA],
            supported_exchanges=list(UPSTOX_SUPPORTED_EXCHANGES),
            supported_asset_classes=[
                AssetClass.EQUITY,
                AssetClass.ETF,
                AssetClass.INDEX,
            ],
            supports_incremental=True,
            supports_pagination=True,
            metadata={
                "access_scope": "PERSONAL",
                "data_classification": "PERSONAL_RESTRICTED",
                "feed_version": self.settings.UPSTOX_MARKET_FEED_VERSION,
                "feed_modes": list(UPSTOX_FEED_MODES),
                "read_only": True,
                "policy_url": UPSTOX_POLICY_URL,
            },
        )

    async def health_check(self) -> ProviderHealthInfo:
        checked_at = datetime.now(timezone.utc)
        if not self.settings.UPSTOX_ENABLED:
            return ProviderHealthInfo(
                provider_code=UPSTOX_REGISTRY_CODE,
                healthy=False,
                checked_at=checked_at,
                message="Upstox provider is disabled (UPSTOX_ENABLED=false).",
                details={"enabled": False, "has_token": self.client.has_token, "access_mode": self.settings.UPSTOX_ACCESS_MODE},
            )
        if not self.client.has_token:
            return ProviderHealthInfo(
                provider_code=UPSTOX_REGISTRY_CODE,
                healthy=False,
                checked_at=checked_at,
                message="Upstox Analytics Token is missing.",
                details={"enabled": True, "has_token": False, "access_mode": self.settings.UPSTOX_ACCESS_MODE},
            )
        return ProviderHealthInfo(
            provider_code=UPSTOX_REGISTRY_CODE,
            healthy=True,
            checked_at=checked_at,
            message="Upstox personal research provider configured (read-only Analytics Token).",
            details={"enabled": True, "has_token": True, "access_mode": self.settings.UPSTOX_ACCESS_MODE},
        )

    def register_instrument_records(self, records: list[DiscoveredInstrumentRecord]) -> None:
        """Load bounded Upstox instrument records for deterministic key-to-instrument mapping."""
        for rec in records:
            self._instrument_catalogue[rec.provider_instrument_id] = rec

    @staticmethod
    def build_instrument_record(
        *,
        exchange_code: str,
        symbol: str,
        isin: str | None = None,
        instrument_key: str,
        name: str,
        asset_class: AssetClass = AssetClass.EQUITY,
        lot_size: str | None = None,
        tick_size: str | None = None,
    ) -> DiscoveredInstrumentRecord:
        """Build a normalized DiscoveredInstrumentRecord from Upstox instrument metadata."""
        ex = exchange_code.strip().upper()
        if ex not in UPSTOX_SUPPORTED_EXCHANGES:
            raise ValueError(f"Unsupported Upstox exchange '{exchange_code}'. Allowed: {UPSTOX_SUPPORTED_EXCHANGES}")
        return DiscoveredInstrumentRecord(
            exchange_code=ex,
            market=Market.INDIA,
            asset_class=asset_class,
            symbol=symbol.strip().upper(),
            trading_symbol=symbol.strip().upper(),
            name=name.strip(),
            isin=isin.strip().upper() if isin else None,
            exchange_instrument_id=instrument_key,
            currency="INR",
            lot_size=lot_size,
            tick_size=tick_size,
            status=InstrumentStatus.ACTIVE,
            provider_instrument_id=instrument_key,
            provider_symbol=symbol.strip().upper(),
            provider_metadata={
                "provider_code": "UPSTOX",
                "instrument_key": instrument_key,
                "data_classification": "PERSONAL_RESTRICTED",
            },
        )

    async def discover_instruments(
        self, request: InstrumentDiscoveryRequest
    ) -> InstrumentDiscoveryPage:
        """Return bounded discovered instruments for NSE or BSE without full-universe crawl."""
        ex = request.exchange_code.strip().upper()
        if ex not in UPSTOX_SUPPORTED_EXCHANGES:
            return InstrumentDiscoveryPage(records=[], total_returned=0, has_more=False)
        filtered = [
            rec for rec in self._instrument_catalogue.values() if rec.exchange_code == ex
        ]
        limit = min(request.page_size, 500)
        offset = int(request.cursor) if request.cursor and request.cursor.isdigit() else 0
        page = filtered[offset : offset + limit]
        next_cursor = str(offset + limit) if offset + limit < len(filtered) else None
        return InstrumentDiscoveryPage(
            records=page,
            next_cursor=next_cursor,
            has_more=next_cursor is not None,
            total_returned=len(page),
        )

    async def get_instrument_metadata(
        self, request: InstrumentMetadataRequest
    ) -> DiscoveredInstrumentRecord | None:
        """Retrieve a single instrument record by provider instrument_key or symbol."""
        if request.provider_instrument_id and request.provider_instrument_id in self._instrument_catalogue:
            return self._instrument_catalogue[request.provider_instrument_id]
        target_sym = (request.symbol or "").strip().upper()
        target_ex = request.exchange_code.strip().upper()
        for rec in self._instrument_catalogue.values():
            if rec.exchange_code == target_ex and rec.symbol == target_sym:
                return rec
        return None
