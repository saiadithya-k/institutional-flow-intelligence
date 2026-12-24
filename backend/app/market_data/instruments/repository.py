"""Async SQLAlchemy repository for Instrument Master persistence."""

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.market_data.exchanges.registry import ExchangeMetadata
from app.market_data.instruments.models import (
    Exchange,
    Instrument,
    InstrumentDiscoveryRun,
    ProviderInstrumentMapping,
)


class InstrumentRepository:
    """Data-access layer for exchanges, instruments, mappings, and discovery runs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create_exchange(self, meta: ExchangeMetadata) -> Exchange:
        """Fetch an exchange by code or create it from registry metadata."""
        stmt = select(Exchange).where(Exchange.exchange_code == meta.exchange_code)
        result = await self.session.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing is not None:
            return existing

        exchange = Exchange(
            exchange_code=meta.exchange_code,
            exchange_name=meta.exchange_name,
            market=meta.market.value,
            country=meta.country,
            timezone=meta.timezone,
            currency=meta.currency,
            is_active=meta.is_active,
        )
        self.session.add(exchange)
        await self.session.flush()
        return exchange

    async def get_instrument_by_id(self, instrument_id: int) -> Instrument | None:
        """Retrieve a single instrument with its exchange metadata."""
        stmt = (
            select(Instrument)
            .options(selectinload(Instrument.exchange))
            .where(Instrument.id == instrument_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_instruments(
        self,
        *,
        market: str | None = None,
        exchange_code: str | None = None,
        asset_class: str | None = None,
        status: str | None = None,
        currency: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Instrument], int]:
        """List instruments with filtering, search, pagination, and stable ordering."""
        base_stmt = select(Instrument).options(selectinload(Instrument.exchange))

        if exchange_code:
            base_stmt = base_stmt.join(Instrument.exchange).where(
                Exchange.exchange_code == exchange_code.strip().upper()
            )
        if market:
            base_stmt = base_stmt.where(Instrument.market == market.strip().upper())
        if asset_class:
            base_stmt = base_stmt.where(
                Instrument.asset_class == asset_class.strip().upper()
            )
        if status:
            base_stmt = base_stmt.where(Instrument.status == status.strip().upper())
        if currency:
            base_stmt = base_stmt.where(Instrument.currency == currency.strip().upper())
        if search:
            pattern = f"%{search.strip()}%"
            base_stmt = base_stmt.where(
                or_(
                    Instrument.symbol.ilike(pattern),
                    Instrument.trading_symbol.ilike(pattern),
                    Instrument.name.ilike(pattern),
                )
            )

        count_stmt = select(func.count()).select_from(base_stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one())

        offset = (page - 1) * page_size
        paged_stmt = (
            base_stmt.order_by(Instrument.id.asc()).offset(offset).limit(page_size)
        )
        items = list((await self.session.execute(paged_stmt)).scalars().all())
        return items, total

    async def find_by_active_provider_mapping(
        self, provider_code: str, provider_instrument_id: str
    ) -> Instrument | None:
        """Find an instrument via an active provider mapping."""
        stmt = (
            select(Instrument)
            .join(ProviderInstrumentMapping)
            .where(
                ProviderInstrumentMapping.provider_code == provider_code,
                ProviderInstrumentMapping.provider_instrument_id == provider_instrument_id,
                ProviderInstrumentMapping.is_active.is_(True),
            )
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def find_by_exchange_identity(
        self,
        *,
        exchange_id: int,
        symbol: str,
        asset_class: str,
        exchange_instrument_id: str | None = None,
        isin: str | None = None,
    ) -> Instrument | None:
        """Safely match an existing instrument within the same exchange."""
        if exchange_instrument_id:
            stmt = select(Instrument).where(
                Instrument.exchange_id == exchange_id,
                Instrument.exchange_instrument_id == exchange_instrument_id,
            )
            found = (await self.session.execute(stmt)).scalar_one_or_none()
            if found is not None:
                return found

        if isin:
            stmt = select(Instrument).where(
                Instrument.exchange_id == exchange_id,
                Instrument.isin == isin,
                Instrument.asset_class == asset_class,
            )
            found = (await self.session.execute(stmt)).scalar_one_or_none()
            if found is not None:
                return found

        stmt = select(Instrument).where(
            Instrument.exchange_id == exchange_id,
            Instrument.symbol == symbol,
            Instrument.asset_class == asset_class,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def upsert_provider_mapping(
        self,
        *,
        instrument_id: int,
        provider_code: str,
        provider_instrument_id: str,
        provider_symbol: str,
        provider_metadata: dict,
    ) -> ProviderInstrumentMapping:
        """Create or update the active provider mapping for an instrument."""
        stmt = select(ProviderInstrumentMapping).where(
            ProviderInstrumentMapping.instrument_id == instrument_id,
            ProviderInstrumentMapping.provider_code == provider_code,
            ProviderInstrumentMapping.is_active.is_(True),
        )
        mapping = (await self.session.execute(stmt)).scalar_one_or_none()
        if mapping is None:
            mapping = ProviderInstrumentMapping(
                instrument_id=instrument_id,
                provider_code=provider_code,
                provider_instrument_id=provider_instrument_id,
                provider_symbol=provider_symbol,
                provider_metadata=provider_metadata,
                is_active=True,
            )
            self.session.add(mapping)
        else:
            mapping.provider_instrument_id = provider_instrument_id
            mapping.provider_symbol = provider_symbol
            mapping.provider_metadata = provider_metadata
        await self.session.flush()
        return mapping

    async def get_discovery_run(self, run_id: int) -> InstrumentDiscoveryRun | None:
        """Retrieve a single discovery run by ID."""
        stmt = select(InstrumentDiscoveryRun).where(InstrumentDiscoveryRun.id == run_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_discovery_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[InstrumentDiscoveryRun], int]:
        """List historical discovery runs ordered newest first."""
        count_stmt = select(func.count()).select_from(InstrumentDiscoveryRun)
        total = int((await self.session.execute(count_stmt)).scalar_one())

        offset = (page - 1) * page_size
        stmt = (
            select(InstrumentDiscoveryRun)
            .order_by(InstrumentDiscoveryRun.id.desc())
            .offset(offset)
            .limit(page_size)
        )
        items = list((await self.session.execute(stmt)).scalars().all())
        return items, total

