"""Centralized application settings loaded from environment variables."""

from functools import lru_cache
import secrets
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration validated via Pydantic Settings."""

    PROJECT_NAME: str = "Institutional Flow Intelligence"
    PROJECT_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    APP_ENV: Literal["development", "testing", "staging", "production"] = "development"
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = Field(default=8000, ge=1, le=65535)
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    DATABASE_URL: str
    REDIS_URL: str
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=list)

    ENABLE_PAPER_TRADING: bool = True
    ENABLE_LIVE_TRADING: bool = False
    AUTH_ENABLED: bool = True
    # Set to false once your own accounts exist, so nobody else can create one.
    ALLOW_REGISTRATION: bool = True

    # M3.8 Authentication, JWT & RBAC Security Configuration
    JWT_SECRET_KEY: SecretStr | None = None
    JWT_ISSUER: str = "ifi-platform"
    JWT_AUDIENCE: str = "ifi-api"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30, ge=1, le=1440)
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1, le=90)
    AUTH_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=20, ge=1, le=1000)
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1, le=3600)
    SUPER_ADMIN_BOOTSTRAP_EMAIL: str | None = None
    SUPER_ADMIN_BOOTSTRAP_PASSWORD: SecretStr | None = None

    # M3.5 Background Worker & Scheduler Runtime Configuration
    ENABLE_BACKGROUND_WORKERS: bool = False
    ENABLE_SCHEDULER_JOBS: bool = True
    WORKER_CONSUMER_GROUP: str = "ifi-workers"
    WORKER_CONCURRENCY: int = Field(default=4, ge=1, le=64)
    WORKER_SHUTDOWN_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.0, le=120.0)
    SCHEDULER_TICK_INTERVAL_SECONDS: float = Field(default=30.0, gt=0.5, le=3600.0)

    # Free local AI (Ollama). Only this computer may be used; "host.docker.internal" is this computer
    # as seen from a Docker container.
    LOCAL_LLM_BASE_URL: str = "http://127.0.0.1:11434"
    LOCAL_LLM_MODEL: str = "llama3.2:3b"
    LOCAL_LLM_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0.0, le=120.0)

    DISCOVERY_DEFAULT_PAGE_SIZE: int = Field(default=100, ge=1, le=5000)
    DISCOVERY_MAX_BATCH_SIZE: int = Field(default=5000, ge=1, le=50000)
    DISABLED_PROVIDERS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Providers whose terms the owner has read and accepted for this use: BINANCE, ALPACA, UPSTOX.
    # Leave it empty until then. A provider that is not listed stays blocked.
    ACCEPTED_PROVIDER_TERMS: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Commercial sources of the Global Terminal whose terms the owner has read and accepted for personal use.
    # Public sources (governments, central banks, Wikipedia) need no entry.
    GLOBAL_SOURCES_ACCEPTED: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Add the starter list of exchanges, stocks, coins and sectors at startup if it is missing.
    LOAD_STARTER_LIST: bool = True
    # Live coins alone can add several GB of single trades a day. Older ones are deleted; results stay.
    TRADE_KEEP_DAYS: int = Field(default=2, ge=1, le=3650)

    # Binance Spot public market-data configuration (disabled by default; no API keys required)
    BINANCE_ENABLED: bool = False
    BINANCE_REST_BASE_URL: str = "https://data-api.binance.vision"
    BINANCE_WS_BASE_URL: str = "wss://data-stream.binance.vision"
    BINANCE_INITIAL_SYMBOLS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
    )
    BINANCE_INITIAL_TIMEFRAMES: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["1m", "5m", "15m", "1h", "4h", "1d"]
    )
    BINANCE_HISTORICAL_DAYS: int = Field(default=30, ge=1, le=365)
    BINANCE_MAX_SYMBOLS_PER_CONNECTION: int = Field(default=50, ge=1, le=1024)
    BINANCE_RECONNECT_MAX_RETRIES: int = Field(default=5, ge=0, le=50)
    BINANCE_MAX_BUFFER_SIZE: int = Field(default=1000, ge=10, le=50000)
    BINANCE_REQUEST_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0.0, le=60.0)

    # Frankfurter FX Reference Data configuration (disabled by default; no API keys required)
    FRANKFURTER_ENABLED: bool = False
    FRANKFURTER_BASE_URL: str = "https://api.frankfurter.dev"
    FRANKFURTER_INITIAL_BASE_CURRENCY: str = "USD"
    FRANKFURTER_INITIAL_QUOTE_CURRENCIES: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["INR", "EUR", "GBP", "JPY", "CHF", "SGD"]
    )
    FRANKFURTER_INITIAL_HISTORY_DAYS: int = Field(default=365, ge=1, le=3650)
    FRANKFURTER_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    FRANKFURTER_MAX_RETRIES: int = Field(default=3, ge=0, le=20)
    FRANKFURTER_SYNC_BATCH_SIZE: int = Field(default=90, ge=1, le=365)

    # FRED Macroeconomic Data configuration (disabled by default; API key via env only)
    FRED_ENABLED: bool = False
    FRED_API_BASE_URL: str = "https://api.stlouisfed.org/fred"
    FRED_API_KEY: SecretStr | None = None
    FRED_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    FRED_MAX_RETRIES: int = Field(default=3, ge=0, le=20)
    FRED_OBSERVATION_BATCH_SIZE: int = Field(default=10000, ge=1, le=100000)
    FRED_INITIAL_HISTORY_YEARS: int = Field(default=10, ge=1, le=100)
    FRED_SYNC_INTERVAL_MINUTES: int = Field(default=60, ge=1, le=10080)
    FRED_INITIAL_SERIES: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "DFF",
            "FEDFUNDS",
            "CPIAUCSL",
            "PCEPI",
            "UNRATE",
            "PAYEMS",
            "DGS2",
            "DGS10",
            "T10Y2Y",
            "GDPC1",
            "M2SL",
        ]
    )

    # SEC EDGAR Public Filings & Ownership configuration (disabled by default; User-Agent required)
    SEC_EDGAR_ENABLED: bool = False
    SEC_EDGAR_DATA_BASE_URL: str = "https://data.sec.gov"
    SEC_EDGAR_WEB_BASE_URL: str = "https://www.sec.gov"
    SEC_EDGAR_USER_AGENT: str = ""
    SEC_EDGAR_CONTACT_EMAIL: str = ""
    SEC_EDGAR_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    SEC_EDGAR_MAX_RETRIES: int = Field(default=3, ge=0, le=20)
    SEC_EDGAR_MAX_REQUESTS_PER_SECOND: float = Field(default=5.0, gt=0.0, le=10.0)
    SEC_EDGAR_INITIAL_BACKFILL_DAYS: int = Field(default=365, ge=1, le=3650)
    SEC_EDGAR_SYNC_INTERVAL_MINUTES: int = Field(default=60, ge=1, le=10080)
    SEC_EDGAR_WATCHLIST_CIKS: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Twelve Data Market Data configuration (disabled by default; API key via env only)
    TWELVE_DATA_ENABLED: bool = False
    TWELVE_DATA_API_KEY: SecretStr | None = None
    TWELVE_DATA_BASE_URL: str = "https://api.twelvedata.com"
    TWELVE_DATA_WS_URL: str = "wss://ws.twelvedata.com"
    TWELVE_DATA_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    TWELVE_DATA_MAX_RETRIES: int = Field(default=3, ge=0, le=20)
    TWELVE_DATA_MAX_SYMBOLS_PER_BATCH: int = Field(default=10, ge=1, le=120)
    TWELVE_DATA_MAX_API_CREDITS_PER_MINUTE: int = Field(default=8, ge=1, le=1000)
    TWELVE_DATA_MAX_DAILY_API_CREDITS: int = Field(default=800, ge=1, le=100000)
    TWELVE_DATA_WATCHLIST: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["AAPL", "MSFT", "SPY"]
    )

    # Alpaca Market Data configuration (disabled by default; Basic IEX plan, no brokerage trading)
    ALPACA_ENABLED: bool = False
    ALPACA_API_KEY: SecretStr | None = None
    ALPACA_API_SECRET: SecretStr | None = None
    ALPACA_DATA_BASE_URL: str = "https://data.alpaca.markets"
    ALPACA_STOCK_WS_URL: str = "wss://stream.data.alpaca.markets/v2/iex"
    ALPACA_FEED: str = "iex"
    ALPACA_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    ALPACA_MAX_RETRIES: int = Field(default=3, ge=0, le=20)
    ALPACA_MAX_HISTORICAL_REQUESTS_PER_MINUTE: int = Field(default=200, ge=1, le=10000)
    ALPACA_MAX_WS_SYMBOLS: int = Field(default=30, ge=1, le=30)
    ALPACA_WATCHLIST: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["AAPL", "MSFT", "SPY"]
    )

    # Upstox Personal Research Market Data (Disabled by default; single-user PERSONAL scope only)
    UPSTOX_ENABLED: bool = False
    UPSTOX_ACCESS_MODE: Literal["personal"] = "personal"
    UPSTOX_API_BASE_URL: str = "https://api.upstox.com"
    UPSTOX_ANALYTICS_TOKEN: SecretStr | None = None
    UPSTOX_MARKET_FEED_VERSION: Literal["v3"] = "v3"
    UPSTOX_CONNECTION_ENABLED: bool = False
    UPSTOX_MAX_RECONNECT_ATTEMPTS: int = Field(default=5, ge=0, le=20)
    UPSTOX_RECONNECT_BACKOFF_SECONDS: float = Field(default=2.0, gt=0.0, le=60.0)
    UPSTOX_HEARTBEAT_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0.0, le=300.0)
    UPSTOX_REQUEST_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=60.0)
    UPSTOX_MAX_RETRIES: int = Field(default=3, ge=0, le=10)
    UPSTOX_INITIAL_HISTORY_DAYS: int = Field(default=30, ge=1, le=3650)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Ensure DATABASE_URL is a non-empty PostgreSQL connection string."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL must not be empty.")
        if not cleaned.startswith(("postgresql://", "postgresql+asyncpg://", "postgresql+psycopg://")):
            raise ValueError(
                "DATABASE_URL must use a PostgreSQL scheme "
                "(postgresql://, postgresql+asyncpg://, or postgresql+psycopg://)."
            )
        return cleaned

    @field_validator("REDIS_URL")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        """Ensure REDIS_URL is a non-empty Redis connection string."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("REDIS_URL must not be empty.")
        if not cleaned.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must start with redis:// or rediss://.")
        return cleaned

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        """Parse CORS_ORIGINS from comma-separated string or list."""
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        if isinstance(value, list):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or list of strings.")

    @field_validator("DISABLED_PROVIDERS", mode="before")
    @classmethod
    def parse_disabled_providers(cls, value: Any) -> list[str]:
        """Parse DISABLED_PROVIDERS from comma-separated string or list."""
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [p.strip().lower() for p in value.split(",") if p.strip()]
        if isinstance(value, list):
            return [str(p).strip().lower() for p in value if str(p).strip()]
        raise ValueError("DISABLED_PROVIDERS must be a comma-separated string or list.")

    @field_validator("ACCEPTED_PROVIDER_TERMS", mode="before")
    @classmethod
    def parse_accepted_terms(cls, value: Any) -> list[str]:
        """Parse ACCEPTED_PROVIDER_TERMS and reject names it does not apply to."""
        items = value.split(",") if isinstance(value, str) else list(value or [])
        codes = [str(p).strip().upper() for p in items if str(p).strip()]
        unknown = sorted(set(codes) - {"BINANCE", "ALPACA", "UPSTOX"})
        if unknown:
            raise ValueError(f"ACCEPTED_PROVIDER_TERMS supports only BINANCE, ALPACA and UPSTOX, not {unknown}.")
        return codes

    @field_validator("GLOBAL_SOURCES_ACCEPTED", mode="before")
    @classmethod
    def parse_global_sources(cls, value: Any) -> list[str]:
        """Parse GLOBAL_SOURCES_ACCEPTED and reject names that do not exist, so a typing mistake is noticed."""
        from app.global_terminal.sources import SOURCES

        items = value.split(",") if isinstance(value, str) else list(value or [])
        codes = [str(p).strip().upper() for p in items if str(p).strip()]
        optional = {c for c, s in SOURCES.items() if s.needs_acceptance}
        unknown = sorted(set(codes) - optional)
        if unknown:
            raise ValueError(f"GLOBAL_SOURCES_ACCEPTED has unknown names {unknown}. Use {sorted(optional)}.")
        return codes

    @field_validator("BINANCE_INITIAL_SYMBOLS", mode="before")
    @classmethod
    def parse_binance_symbols(cls, value: Any) -> list[str]:
        """Parse BINANCE_INITIAL_SYMBOLS from comma-separated string or list."""
        if value is None or value == "":
            return ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
        if isinstance(value, str):
            return [s.strip().upper() for s in value.split(",") if s.strip()]
        if isinstance(value, list):
            return [str(s).strip().upper() for s in value if str(s).strip()]
        raise ValueError("BINANCE_INITIAL_SYMBOLS must be a comma-separated string or list.")

    @field_validator("BINANCE_INITIAL_TIMEFRAMES", mode="before")
    @classmethod
    def parse_binance_timeframes(cls, value: Any) -> list[str]:
        """Parse BINANCE_INITIAL_TIMEFRAMES from comma-separated string or list."""
        if value is None or value == "":
            return ["1m", "5m", "15m", "1h", "4h", "1d"]
        if isinstance(value, str):
            return [tf.strip() for tf in value.split(",") if tf.strip()]
        if isinstance(value, list):
            return [str(tf).strip() for tf in value if str(tf).strip()]
        raise ValueError("BINANCE_INITIAL_TIMEFRAMES must be a comma-separated string or list.")

    @field_validator("FRANKFURTER_INITIAL_BASE_CURRENCY")
    @classmethod
    def normalize_frankfurter_base(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("FRANKFURTER_INITIAL_BASE_CURRENCY must not be empty.")
        return cleaned

    @field_validator("FRANKFURTER_INITIAL_QUOTE_CURRENCIES", mode="before")
    @classmethod
    def parse_frankfurter_quotes(cls, value: Any) -> list[str]:
        """Parse FRANKFURTER_INITIAL_QUOTE_CURRENCIES from comma-separated string or list."""
        if value is None or value == "":
            return ["INR", "EUR", "GBP", "JPY", "CHF", "SGD"]
        if isinstance(value, str):
            return [c.strip().upper() for c in value.split(",") if c.strip()]
        if isinstance(value, list):
            return [str(c).strip().upper() for c in value if str(c).strip()]
        raise ValueError("FRANKFURTER_INITIAL_QUOTE_CURRENCIES must be a comma-separated string or list.")

    @field_validator("FRED_INITIAL_SERIES", mode="before")
    @classmethod
    def parse_fred_series(cls, value: Any) -> list[str]:
        """Parse FRED_INITIAL_SERIES from comma-separated string or list."""
        if value is None or value == "":
            return [
                "DFF",
                "FEDFUNDS",
                "CPIAUCSL",
                "PCEPI",
                "UNRATE",
                "PAYEMS",
                "DGS2",
                "DGS10",
                "T10Y2Y",
                "GDPC1",
                "M2SL",
            ]
        if isinstance(value, str):
            return [s.strip().upper() for s in value.split(",") if s.strip()]
        if isinstance(value, list):
            return [str(s).strip().upper() for s in value if str(s).strip()]
        raise ValueError("FRED_INITIAL_SERIES must be a comma-separated string or list.")

    @field_validator("SEC_EDGAR_WATCHLIST_CIKS", mode="before")
    @classmethod
    def parse_sec_watchlist_ciks(cls, value: Any) -> list[str]:
        """Parse SEC_EDGAR_WATCHLIST_CIKS from comma-separated string or list."""
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [c.strip() for c in value.split(",") if c.strip()]
        if isinstance(value, list):
            return [str(c).strip() for c in value if str(c).strip()]
        raise ValueError("SEC_EDGAR_WATCHLIST_CIKS must be a comma-separated string or list.")

    @field_validator("TWELVE_DATA_WATCHLIST", "ALPACA_WATCHLIST", mode="before")
    @classmethod
    def parse_provider_watchlist(cls, value: Any) -> list[str]:
        if value is None or value == "":
            return ["AAPL", "MSFT", "SPY"]
        if isinstance(value, str):
            return [s.strip().upper() for s in value.split(",") if s.strip()]
        if isinstance(value, list):
            return [str(s).strip().upper() for s in value if str(s).strip()]
        raise ValueError("Provider watchlist must be a comma-separated string or list.")

    @field_validator("ALPACA_FEED")
    @classmethod
    def validate_alpaca_feed(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned != "iex":
            raise ValueError(
                "ALPACA_FEED must be 'iex' on the Basic plan; paid SIP feed is not permitted."
            )
        return cleaned

    @field_validator("ENABLE_LIVE_TRADING")
    @classmethod
    def enforce_live_trading_disabled(cls, value: bool) -> bool:
        """Prevent live trading from being enabled without brokerage integration."""
        if value:
            raise ValueError(
                "ENABLE_LIVE_TRADING must remain false in Milestone 1."
            )
        return value

    @model_validator(mode="after")
    def validate_security_secrets(self) -> "Settings":
        raw_secret = self.JWT_SECRET_KEY.get_secret_value() if self.JWT_SECRET_KEY else ""
        if self.APP_ENV == "production":
            if len(raw_secret.strip()) < 32:
                raise ValueError(
                    "JWT_SECRET_KEY (>= 32 chars) is mandatory in production environment."
                )
        elif not raw_secret.strip():
            # Ephemeral per-process random key for local dev/test only (never hardcoded).
            self.JWT_SECRET_KEY = SecretStr(secrets.token_urlsafe(48))
        return self

    @property
    def docs_enabled(self) -> bool:
        """Enable interactive Swagger/ReDoc documentation outside production."""
        return self.APP_ENV != "production"

    @property
    def sync_database_url(self) -> str:
        """Return a synchronous SQLAlchemy URL for tools such as Alembic."""
        if self.DATABASE_URL.startswith("postgresql+asyncpg://"):
            return self.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
        return self.DATABASE_URL


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

