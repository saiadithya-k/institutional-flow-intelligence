"""System information response schemas."""

from pydantic import BaseModel


class TradingModeFlags(BaseModel):
    """Non-sensitive execution mode flags."""

    paper_trading_enabled: bool
    live_trading_enabled: bool


class SystemInfoResponse(BaseModel):
    """Public system metadata for diagnostics and UI bootstrapping."""

    name: str
    version: str
    environment: str
    api_prefix: str
    python_version: str
    trading_modes: TradingModeFlags
    docs_enabled: bool

