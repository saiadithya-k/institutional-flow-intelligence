"""Trade normalization, decimal trade-value calculation, and provider trade-capability registry."""

from datetime import timezone
from decimal import Decimal
import hashlib
import json

from app.entitlements.enums import DataClassification
from app.market_data.flow.schemas import (
    NormalizedTradeObservation,
    ProviderTradeCapability,
    RawTradeInput,
)
from app.market_data.providers.binance.schemas import BinanceTrade

_PROVIDER_TRADE_CAPABILITIES: dict[str, ProviderTradeCapability] = {
    "BINANCE": ProviderTradeCapability(
        provider_code="BINANCE",
        trade_level_supported=True,
        has_explicit_aggressor_field=True,
        notes=(
            "Binance Spot /api/v3/trades and /api/v3/aggTrades provide exchange_trade_id "
            "and is_buyer_maker (buyer is maker => seller-initiated; buyer is taker => buyer-initiated)."
        ),
    ),
    "ALPACA": ProviderTradeCapability(
        provider_code="ALPACA",
        trade_level_supported=True,
        has_explicit_aggressor_field=False,
        notes="Alpaca IEX trades provide individual execution price, size, and timestamp without explicit aggressor side.",
    ),
    "UPSTOX": ProviderTradeCapability(
        provider_code="UPSTOX",
        trade_level_supported=False,
        has_explicit_aggressor_field=False,
        notes=(
            "Upstox Market Feed V3 (ltpc, option_greeks, full, full_d30) provides snapshot/update "
            "quotes, LTP, LTQ, and depth, NOT a complete stream of individual exchange executions or aggressor side. "
            "Quote/LTP updates are never fabricated into trade records."
        ),
    ),
    "TWELVE_DATA": ProviderTradeCapability(
        provider_code="TWELVE_DATA",
        trade_level_supported=False,
        has_explicit_aggressor_field=False,
        notes="Twelve Data provides OHLCV time series and quotes; individual trade executions are unavailable.",
    ),
    "FRANKFURTER": ProviderTradeCapability(
        provider_code="FRANKFURTER",
        trade_level_supported=False,
        has_explicit_aggressor_field=False,
        notes="Daily FX reference rates only (not executable trade feed).",
    ),
    "FRED": ProviderTradeCapability(
        provider_code="FRED",
        trade_level_supported=False,
        has_explicit_aggressor_field=False,
        notes="Macroeconomic series observations only.",
    ),
    "SEC_EDGAR": ProviderTradeCapability(
        provider_code="SEC_EDGAR",
        trade_level_supported=False,
        has_explicit_aggressor_field=False,
        notes="Regulatory filings and ownership disclosures only.",
    ),
}


def list_provider_trade_capabilities() -> list[ProviderTradeCapability]:
    """Return documented trade-level capabilities for all known providers."""
    return list(_PROVIDER_TRADE_CAPABILITIES.values())


def get_provider_trade_capability(provider_code: str) -> ProviderTradeCapability | None:
    """Return trade-level capability for a normalized provider code."""
    return _PROVIDER_TRADE_CAPABILITIES.get(provider_code.strip().upper())


def normalize_trade_observation(raw: RawTradeInput) -> NormalizedTradeObservation:
    """Validate and normalize a genuine trade observation into decimal-safe canonical form."""
    if not raw.trade_price.is_finite() or raw.trade_price <= Decimal("0"):
        raise ValueError(f"Invalid trade_price: {raw.trade_price}")
    if not raw.trade_quantity.is_finite() or raw.trade_quantity <= Decimal("0"):
        raise ValueError(f"Invalid trade_quantity: {raw.trade_quantity}")
    if raw.source_timestamp.tzinfo is None:
        src_ts = raw.source_timestamp.replace(tzinfo=timezone.utc)
    else:
        src_ts = raw.source_timestamp.astimezone(timezone.utc)
    recv_ts = (
        raw.received_timestamp.replace(tzinfo=timezone.utc)
        if raw.received_timestamp.tzinfo is None
        else raw.received_timestamp.astimezone(timezone.utc)
    )
    quote_ts = None
    if raw.quote_timestamp is not None:
        quote_ts = (
            raw.quote_timestamp.replace(tzinfo=timezone.utc)
            if raw.quote_timestamp.tzinfo is None
            else raw.quote_timestamp.astimezone(timezone.utc)
        )

    trade_value = raw.trade_price * raw.trade_quantity

    fp_payload = {
        "provider": raw.provider_code.strip().upper(),
        "key": raw.provider_instrument_key.strip(),
        "src": src_ts.isoformat(),
        "price": str(raw.trade_price),
        "qty": str(raw.trade_quantity),
        "ex_id": raw.exchange_trade_id,
        "seq": raw.source_sequence,
    }
    fingerprint = hashlib.sha256(
        json.dumps(fp_payload, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32]

    return NormalizedTradeObservation(
        trade_fingerprint=fingerprint,
        exchange_trade_id=raw.exchange_trade_id,
        instrument_id=raw.instrument_id,
        provider_instrument_key=raw.provider_instrument_key.strip(),
        provider_code=raw.provider_code.strip().upper(),
        exchange=raw.exchange.strip().upper(),
        source_timestamp=src_ts,
        received_timestamp=recv_ts,
        trade_price=raw.trade_price,
        trade_quantity=raw.trade_quantity,
        trade_value=trade_value,
        currency=raw.currency.strip().upper(),
        source_sequence=raw.source_sequence,
        explicit_aggressor_side=raw.explicit_aggressor_side,
        is_buyer_maker=raw.is_buyer_maker,
        bid_price_at_trade=raw.bid_price_at_trade,
        ask_price_at_trade=raw.ask_price_at_trade,
        quote_timestamp=quote_ts,
        feed_mode=raw.feed_mode,
        data_classification=raw.data_classification,
        entitlement_reference=raw.entitlement_reference,
        provenance_metadata=dict(raw.provenance_metadata),
    )


def from_binance_trade(
    trade: BinanceTrade,
    *,
    instrument_id: int | None = None,
    quote_currency: str = "USDT",
    entitlement_reference: str | None = None,
) -> RawTradeInput:
    """Adapt a BinanceTrade into RawTradeInput preserving is_buyer_maker provenance."""
    return RawTradeInput(
        provider_code="BINANCE",
        instrument_id=instrument_id,
        provider_instrument_key=trade.symbol,
        exchange="BINANCE",
        source_timestamp=trade.exchange_timestamp,
        trade_price=trade.trade_price,
        trade_quantity=trade.trade_quantity,
        currency=quote_currency,
        exchange_trade_id=str(trade.exchange_trade_id),
        is_buyer_maker=trade.is_buyer_maker,
        feed_mode=trade.trade_kind.lower(),
        data_classification=DataClassification.LICENSED_RESTRICTED,
        entitlement_reference=entitlement_reference,
        provenance_metadata={
            "trade_kind": trade.trade_kind,
            "source_type": trade.source_type,
            "is_buyer_maker": trade.is_buyer_maker,
        },
    )
