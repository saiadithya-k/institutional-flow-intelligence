"""Tests for multi-provider source-aware normalization, registry independence, and events."""

from fastapi.testclient import TestClient

from app.agent_framework.events import AgentEvent, EventType, STREAM_NAMES
from app.core.config import Settings
from app.main import create_app
from app.market_data.timeseries.models import MarketCandle, MarketQuote


def test_source_aware_candle_and_quote_primary_keys() -> None:
    """MarketCandle and MarketQuote include provider_code and feed in primary keys."""
    candle_pk = [col.name for col in MarketCandle.__table__.primary_key.columns]
    assert candle_pk == ["instrument_id", "timeframe", "open_time", "provider_code", "feed"]

    quote_pk = [col.name for col in MarketQuote.__table__.primary_key.columns]
    assert quote_pk == ["instrument_id", "provider_code", "feed", "source_timestamp"]


def test_m2_2_5_redis_events_registered_and_serializable() -> None:
    """All 6 M2.2.5 provider events map to Redis Streams and serialize cleanly."""
    new_events = {
        EventType.MARKET_DATA_TWELVE_DATA_RECEIVED,
        EventType.MARKET_DATA_TWELVE_DATA_FAILED,
        EventType.MARKET_DATA_ALPACA_RECEIVED,
        EventType.MARKET_DATA_ALPACA_FAILED,
        EventType.MARKET_DATA_PROVIDER_ENTITLEMENT_CHANGED,
        EventType.MARKET_DATA_PROVIDER_RATE_LIMITED,
    }
    assert new_events.issubset(set(EventType))
    assert new_events.issubset(set(STREAM_NAMES.keys()))

    evt = AgentEvent(
        event_type=EventType.MARKET_DATA_ALPACA_RECEIVED,
        source_agent_id="alpaca",
        payload={"symbol": "AAPL", "feed": "iex"},
    )
    restored = AgentEvent.from_stream_fields(evt.to_stream_fields())
    assert restored.payload["feed"] == "iex"


def test_independent_provider_registration_in_app_lifespan() -> None:
    """binance_spot, twelve_data, and alpaca register independently in ProviderRegistry."""
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://x:x@localhost:5432/x",
        REDIS_URL="redis://localhost:6379/0",
    )
    app = create_app(settings=settings)
    with TestClient(app):
        codes = {c.provider_code for c in app.state.provider_registry.list_capabilities()}
        assert {"binance_spot", "twelve_data", "alpaca"}.issubset(codes)
