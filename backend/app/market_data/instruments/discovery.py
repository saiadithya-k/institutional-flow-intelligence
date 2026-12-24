"""Provider-independent instrument discovery and idempotent synchronization service."""

from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_framework.audit import AuditLogger, AuditRecord, StructuredAuditLogger
from app.agent_framework.types import AgentRole
from app.core.config import Settings
from app.market_data.domain.enums import DiscoveryRunStatus
from app.market_data.domain.identifiers import ExchangeAwareIdentifier
from app.market_data.exchanges.registry import ExchangeRegistry, get_exchange_registry
from app.market_data.instruments.models import Exchange, Instrument, InstrumentDiscoveryRun
from app.market_data.instruments.repository import InstrumentRepository
from app.market_data.providers.contracts import (
    DiscoveredInstrumentRecord,
    InstrumentDiscoveryRequest,
)
from app.market_data.providers.registry import (
    ProviderRegistry,
    ProviderUnavailableError,
    get_provider_registry,
)

logger = logging.getLogger(__name__)


class InstrumentDiscoveryService:
    """Synchronizes instruments from a registered provider into the instrument master."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        provider_registry: ProviderRegistry | None = None,
        exchange_registry: ExchangeRegistry | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.repo = InstrumentRepository(session)
        self.provider_registry = provider_registry or get_provider_registry()
        self.exchange_registry = exchange_registry or get_exchange_registry()
        self.audit_logger = audit_logger or StructuredAuditLogger()

    async def run_discovery(
        self,
        *,
        provider_code: str,
        exchange_code: str,
        page_size: int | None = None,
    ) -> InstrumentDiscoveryRun:
        """Execute an idempotent discovery synchronization run for a provider & exchange."""
        normalized_provider = provider_code.strip().lower()
        normalized_exchange = exchange_code.strip().upper()

        provider = self.provider_registry.require(normalized_provider)
        caps = provider.capabilities()
        if not caps.is_enabled or normalized_provider in self.settings.DISABLED_PROVIDERS:
            raise ProviderUnavailableError(
                f"Provider '{normalized_provider}' is currently disabled.",
                details={"provider_code": normalized_provider},
            )

        try:
            exchange_meta = self.exchange_registry.require(normalized_exchange)
        except ValueError as exc:
            raise ProviderUnavailableError(
                str(exc), details={"exchange_code": normalized_exchange}
            ) from exc

        if not self.provider_registry.supports_exchange(
            normalized_provider, normalized_exchange
        ):
            raise ProviderUnavailableError(
                f"Provider '{normalized_provider}' does not support exchange '{normalized_exchange}'.",
                details={
                    "provider_code": normalized_provider,
                    "exchange_code": normalized_exchange,
                    "supported_exchanges": caps.supported_exchanges,
                },
            )

        effective_page_size = min(
            page_size or self.settings.DISCOVERY_DEFAULT_PAGE_SIZE,
            self.settings.DISCOVERY_MAX_BATCH_SIZE,
        )

        exchange = await self.repo.get_or_create_exchange(exchange_meta)
        run = InstrumentDiscoveryRun(
            provider_code=normalized_provider,
            exchange_code=normalized_exchange,
            market=exchange_meta.market.value,
            started_at=datetime.now(timezone.utc),
            status=DiscoveryRunStatus.RUNNING.value,
            metadata_json={"page_size": effective_page_size},
        )
        self.session.add(run)
        await self.session.flush()

        errors: list[str] = []
        seen_batch_keys: set[tuple[str, str]] = set()
        cursor: str | None = None
        processed_in_run = 0

        try:
            while processed_in_run < self.settings.DISCOVERY_MAX_BATCH_SIZE:
                page = await provider.discover_instruments(
                    InstrumentDiscoveryRequest(
                        exchange_code=normalized_exchange,
                        market=exchange_meta.market,
                        cursor=cursor,
                        page_size=effective_page_size,
                    )
                )

                for raw_record in page.records:
                    if processed_in_run >= self.settings.DISCOVERY_MAX_BATCH_SIZE:
                        break
                    processed_in_run += 1
                    run.instruments_discovered += 1

                    batch_key = (
                        raw_record.provider_instrument_id.strip(),
                        raw_record.exchange_code.strip().upper(),
                    )
                    if batch_key in seen_batch_keys:
                        run.instruments_rejected += 1
                        errors.append(
                            f"Duplicate record in batch for provider_instrument_id={batch_key[0]}"
                        )
                        continue
                    seen_batch_keys.add(batch_key)

                    try:
                        created = await self._sync_single_record(
                            raw_record=raw_record,
                            exchange=exchange,
                            provider_code=normalized_provider,
                        )
                        if created:
                            run.instruments_created += 1
                        else:
                            run.instruments_updated += 1
                    except Exception as rec_exc:
                        run.instruments_rejected += 1
                        errors.append(
                            f"{raw_record.provider_symbol}: {rec_exc}"
                        )
                        logger.warning(
                            "Rejected instrument record '%s' from '%s': %s",
                            raw_record.provider_symbol,
                            normalized_provider,
                            rec_exc,
                        )

                if not page.has_more or not page.next_cursor:
                    break
                cursor = page.next_cursor

            if errors and (run.instruments_created + run.instruments_updated) > 0:
                run.status = DiscoveryRunStatus.PARTIAL_FAILURE.value
            elif errors and run.instruments_discovered > 0:
                run.status = DiscoveryRunStatus.FAILED.value
            else:
                run.status = DiscoveryRunStatus.COMPLETED.value

        except Exception as exc:
            errors.append(f"Discovery aborted: {exc}")
            run.status = (
                DiscoveryRunStatus.PARTIAL_FAILURE.value
                if (run.instruments_created + run.instruments_updated) > 0
                else DiscoveryRunStatus.FAILED.value
            )
            logger.error(
                "Discovery run %s failed for provider=%s exchange=%s: %s",
                run.id,
                normalized_provider,
                normalized_exchange,
                exc,
            )

        run.completed_at = datetime.now(timezone.utc)
        if errors:
            run.error_summary = "; ".join(errors[:20])

        await self.session.commit()
        await self.session.refresh(run)

        await self.audit_logger.record(
            AuditRecord(
                agent_id="market-data-discovery-service",
                agent_role=AgentRole.MARKET_DATA,
                action="instrument.discovery.run",
                outcome=run.status,
                metadata={
                    "run_id": run.id,
                    "provider_code": normalized_provider,
                    "exchange_code": normalized_exchange,
                    "discovered": run.instruments_discovered,
                    "created": run.instruments_created,
                    "updated": run.instruments_updated,
                    "rejected": run.instruments_rejected,
                },
            )
        )
        return run

    async def _sync_single_record(
        self,
        *,
        raw_record: DiscoveredInstrumentRecord,
        exchange: Exchange,
        provider_code: str,
    ) -> bool:
        """Validate and upsert one instrument within a savepoint. Returns True if created."""
        if raw_record.exchange_code.strip().upper() != exchange.exchange_code:
            raise ValueError(
                f"Record exchange '{raw_record.exchange_code}' does not match '{exchange.exchange_code}'."
            )
        if raw_record.market.value != exchange.market:
            raise ValueError(
                f"Record market '{raw_record.market.value}' does not match '{exchange.market}'."
            )

        ident = ExchangeAwareIdentifier(
            exchange_code=raw_record.exchange_code,
            market=raw_record.market,
            asset_class=raw_record.asset_class,
            symbol=raw_record.symbol,
            trading_symbol=raw_record.trading_symbol,
            isin=raw_record.isin,
            exchange_instrument_id=raw_record.exchange_instrument_id,
            base_asset=raw_record.base_asset,
            quote_asset=raw_record.quote_asset,
        )

        now = datetime.now(timezone.utc)
        async with self.session.begin_nested():
            existing = await self.repo.find_by_active_provider_mapping(
                provider_code, raw_record.provider_instrument_id
            )
            if existing is None:
                existing = await self.repo.find_by_exchange_identity(
                    exchange_id=exchange.id,
                    symbol=ident.symbol,
                    asset_class=ident.asset_class.value,
                    exchange_instrument_id=ident.exchange_instrument_id,
                    isin=ident.isin,
                )

            provider_meta: dict[str, Any] = dict(raw_record.metadata)
            if raw_record.provider_timestamp is not None:
                provider_meta["provider_timestamp"] = (
                    raw_record.provider_timestamp.astimezone(timezone.utc).isoformat()
                )

            if existing is None:
                instrument = Instrument(
                    exchange_id=exchange.id,
                    market=ident.market.value,
                    asset_class=ident.asset_class.value,
                    symbol=ident.symbol,
                    trading_symbol=ident.trading_symbol,
                    name=raw_record.name.strip() if raw_record.name else None,
                    isin=ident.isin,
                    exchange_instrument_id=ident.exchange_instrument_id,
                    base_asset=ident.base_asset,
                    quote_asset=ident.quote_asset,
                    currency=raw_record.currency.strip().upper(),
                    lot_size=raw_record.lot_size,
                    tick_size=raw_record.tick_size,
                    contract_multiplier=raw_record.contract_multiplier,
                    expiry_date=raw_record.expiry_date,
                    status=raw_record.status.value,
                    metadata_json=provider_meta,
                    first_seen_at=now,
                    last_seen_at=now,
                )
                self.session.add(instrument)
                await self.session.flush()
                await self.repo.upsert_provider_mapping(
                    instrument_id=instrument.id,
                    provider_code=provider_code,
                    provider_instrument_id=raw_record.provider_instrument_id,
                    provider_symbol=raw_record.provider_symbol,
                    provider_metadata=provider_meta,
                )
                return True

            # Update existing instrument safely without overwriting reliable non-null values
            if existing.exchange_id != exchange.id or existing.asset_class != ident.asset_class.value:
                raise ValueError(
                    "Matched instrument belongs to a different exchange or asset class."
                )

            existing.trading_symbol = ident.trading_symbol
            if raw_record.name and raw_record.name.strip():
                existing.name = raw_record.name.strip()
            if ident.isin:
                existing.isin = ident.isin
            if ident.exchange_instrument_id:
                existing.exchange_instrument_id = ident.exchange_instrument_id
            if ident.base_asset:
                existing.base_asset = ident.base_asset
            if ident.quote_asset:
                existing.quote_asset = ident.quote_asset
            if raw_record.lot_size is not None:
                existing.lot_size = raw_record.lot_size
            if raw_record.tick_size is not None:
                existing.tick_size = raw_record.tick_size
            if raw_record.contract_multiplier is not None:
                existing.contract_multiplier = raw_record.contract_multiplier
            if raw_record.expiry_date is not None:
                existing.expiry_date = raw_record.expiry_date
            if raw_record.status.value != "UNKNOWN":
                existing.status = raw_record.status.value
            if provider_meta:
                merged = dict(existing.metadata_json or {})
                merged.update(provider_meta)
                existing.metadata_json = merged
            existing.last_seen_at = now
            await self.session.flush()

            await self.repo.upsert_provider_mapping(
                instrument_id=existing.id,
                provider_code=provider_code,
                provider_instrument_id=raw_record.provider_instrument_id,
                provider_symbol=raw_record.provider_symbol,
                provider_metadata=provider_meta,
            )
            return False

