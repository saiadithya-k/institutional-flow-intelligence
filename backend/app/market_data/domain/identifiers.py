"""Exchange-aware instrument identifiers and normalization helpers."""

import re

from pydantic import BaseModel, Field, field_validator, model_validator

from app.market_data.domain.enums import AssetClass, Market

_WHITESPACE_RE = re.compile(r"\s+")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def normalize_symbol(raw_symbol: str) -> str:
    """Normalize a symbol for canonical exchange-scoped matching without mutating originals."""
    cleaned = _WHITESPACE_RE.sub("", raw_symbol.strip()).upper()
    if not cleaned:
        raise ValueError("Symbol must not be empty.")
    return cleaned


def normalize_exchange_code(raw_code: str) -> str:
    """Normalize an exchange code to uppercase."""
    cleaned = raw_code.strip().upper()
    if not cleaned:
        raise ValueError("Exchange code must not be empty.")
    return cleaned


def normalize_optional_isin(raw_isin: str | None) -> str | None:
    """Validate and normalize an optional ISIN; returns None if blank."""
    if raw_isin is None:
        return None
    cleaned = raw_isin.strip().upper()
    if not cleaned:
        return None
    if not _ISIN_RE.match(cleaned):
        raise ValueError(f"Invalid ISIN format: '{raw_isin}'.")
    return cleaned


class ExchangeAwareIdentifier(BaseModel):
    """Canonical exchange-scoped identity for an instrument."""

    exchange_code: str = Field(min_length=1, max_length=32)
    market: Market
    asset_class: AssetClass
    symbol: str = Field(min_length=1, max_length=64)
    trading_symbol: str = Field(min_length=1, max_length=64)
    isin: str | None = Field(default=None, max_length=12)
    exchange_instrument_id: str | None = Field(default=None, max_length=128)
    base_asset: str | None = Field(default=None, max_length=32)
    quote_asset: str | None = Field(default=None, max_length=32)

    @field_validator("exchange_code")
    @classmethod
    def _clean_exchange_code(cls, v: str) -> str:
        return normalize_exchange_code(v)

    @field_validator("symbol")
    @classmethod
    def _clean_symbol(cls, v: str) -> str:
        return normalize_symbol(v)

    @field_validator("trading_symbol")
    @classmethod
    def _clean_trading_symbol(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("trading_symbol must not be empty.")
        return cleaned

    @field_validator("isin")
    @classmethod
    def _clean_isin(cls, v: str | None) -> str | None:
        return normalize_optional_isin(v)

    @field_validator("exchange_instrument_id", "base_asset", "quote_asset")
    @classmethod
    def _clean_optional_upper(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper()
        return cleaned or None

    @model_validator(mode="after")
    def validate_crypto_assets(self) -> "ExchangeAwareIdentifier":
        """Require base_asset and quote_asset for cryptocurrency instruments."""
        crypto_classes = {
            AssetClass.CRYPTO_SPOT,
            AssetClass.CRYPTO_PERPETUAL,
            AssetClass.CRYPTO_FUTURE,
        }
        if self.market == Market.CRYPTO or self.asset_class in crypto_classes:
            if not self.base_asset or not self.quote_asset:
                raise ValueError(
                    "Crypto instruments require both base_asset and quote_asset."
                )
        return self


class ProviderIdentifier(BaseModel):
    """Provider-specific identifier linked to an internal instrument."""

    provider_code: str = Field(min_length=1, max_length=64)
    provider_instrument_id: str = Field(min_length=1, max_length=128)
    provider_symbol: str = Field(min_length=1, max_length=128)

    @field_validator("provider_code")
    @classmethod
    def _clean_provider_code(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned:
            raise ValueError("provider_code must not be empty.")
        return cleaned

