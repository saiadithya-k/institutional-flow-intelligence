"""Query service for instruments, exchanges, markets, providers, and discovery runs."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.market_data.domain.enums import AssetClass, Market
from app.market_data.exchanges.registry import ExchangeRegistry, get_exchange_registry
from app.market_data.instruments.models import Instrument, InstrumentDiscoveryRun
from app.market_data.instruments.repository import InstrumentRepository
from app.market_data.instruments.schemas import ExchangeResponse, MarketInfoResponse
from app.market_data.providers.contracts import ProviderCapability
from app.market_data.providers.registry import ProviderRegistry, get_provider_registry


class ResourceNotFoundError(IFIException):
    """Raised when an instrument or discovery run ID does not exist."""

    def __init__(self, resource: str, resource_id: int) -> None:
        super().__init__(
            message=f"{resource} with id {resource_id} was not found.",
            status_code=404,
            error_code="resource_not_found",
            details={"resource": resource, "id": resource_id},
        )


class InstrumentQueryService:
    """Read-only query service for instrument master and metadata endpoints."""

    def __init__(
        self,
        session: AsyncSession,
        provider_registry: ProviderRegistry | None = None,
        exchange_registry: ExchangeRegistry | None = None,
    ) -> None:
        self.repo = InstrumentRepository(session)
        self.provider_registry = provider_registry or get_provider_registry()
        self.exchange_registry = exchange_registry or get_exchange_registry()

    async def list_instruments(
        self,
        *,
        market: Market | None = None,
        exchange: str | None = None,
        asset_class: AssetClass | None = None,
        status: str | None = None,
        currency: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Instrument], int]:
        return await self.repo.list_instruments(
            market=market.value if market else None,
            exchange_code=exchange,
            asset_class=asset_class.value if asset_class else None,
            status=status,
            currency=currency,
            search=search,
            page=page,
            page_size=page_size,
        )

    async def get_instrument(self, instrument_id: int) -> Instrument:
        instrument = await self.repo.get_instrument_by_id(instrument_id)
        if instrument is None:
            raise ResourceNotFoundError("Instrument", instrument_id)
        return instrument

    def list_exchanges(self, market: Market | None = None) -> list[ExchangeResponse]:
        return [
            ExchangeResponse(
                exchange_code=ex.exchange_code,
                exchange_name=ex.exchange_name,
                market=ex.market,
                country=ex.country,
                timezone=ex.timezone,
                currency=ex.currency,
                supported_asset_classes=list(ex.supported_asset_classes),
                is_active=ex.is_active,
            )
            for ex in self.exchange_registry.list_all(market=market)
        ]

    def list_markets(self) -> list[MarketInfoResponse]:
        results: list[MarketInfoResponse] = []
        for market in Market:
            exchanges = self.exchange_registry.list_all(market=market)
            asset_classes = sorted(
                {ac for ex in exchanges for ac in ex.supported_asset_classes},
                key=lambda item: item.value,
            )
            results.append(
                MarketInfoResponse(
                    market=market,
                    asset_classes=asset_classes,
                    exchanges=[ex.exchange_code for ex in exchanges],
                )
            )
        return results

    def list_providers(self) -> list[ProviderCapability]:
        return self.provider_registry.list_capabilities()

    async def list_discovery_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[InstrumentDiscoveryRun], int]:
        return await self.repo.list_discovery_runs(page=page, page_size=page_size)

    async def get_discovery_run(self, run_id: int) -> InstrumentDiscoveryRun:
        run = await self.repo.get_discovery_run(run_id)
        if run is None:
            raise ResourceNotFoundError("InstrumentDiscoveryRun", run_id)
        return run

