"""FredProvider implementing ReferenceDataProvider for FRED API v1."""

from datetime import date, datetime, timezone
import time
from typing import Any

from app.core.config import Settings
from app.market_data.providers.fred.client import FredClient
from app.market_data.providers.fred.constants import FRED_PROVIDER_CODE
from app.market_data.providers.fred.schemas import (
    FredObservationsPage,
    FredReleaseItem,
    FredSeriesMetadata,
    FredSourceItem,
    FredTagItem,
)
from app.market_data.providers.reference import ReferenceDataProvider
from app.macro.validators import (
    normalize_series_id,
    parse_fred_observation,
    parse_fred_series,
)


class FredProvider(ReferenceDataProvider):
    """Macroeconomic reference-data provider backed by FRED API v1."""

    def __init__(
        self,
        settings: Settings,
        client: FredClient | None = None,
    ) -> None:
        self.settings = settings
        raw_key = (
            settings.FRED_API_KEY.get_secret_value()
            if settings.FRED_API_KEY is not None
            else None
        )
        self.client = client or FredClient(
            api_key=raw_key,
            base_url=settings.FRED_API_BASE_URL,
            timeout_seconds=settings.FRED_REQUEST_TIMEOUT_SECONDS,
            max_retries=settings.FRED_MAX_RETRIES,
        )

    @property
    def provider_code(self) -> str:
        return FRED_PROVIDER_CODE

    def capabilities(self) -> dict[str, Any]:
        return {
            "provider_code": FRED_PROVIDER_CODE,
            "provider_name": "Federal Reserve Economic Data (FRED v1)",
            "data_type": "MACROECONOMIC_SERIES",
            "is_enabled": self.settings.FRED_ENABLED,
            "api_key_configured": self.client.has_api_key,
            "curated_series": self.settings.FRED_INITIAL_SERIES,
        }

    async def health_check(self) -> dict[str, Any]:
        if not self.settings.FRED_ENABLED:
            return {
                "provider_code": FRED_PROVIDER_CODE,
                "enabled": False,
                "configured": self.client.has_api_key,
                "healthy": False,
                "message": "FRED provider is disabled (FRED_ENABLED=false).",
            }
        if not self.client.has_api_key:
            return {
                "provider_code": FRED_PROVIDER_CODE,
                "enabled": True,
                "configured": False,
                "healthy": False,
                "message": "FRED_API_KEY is not configured.",
            }
        start = time.perf_counter()
        try:
            await self.client.get_releases(limit=1)
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": FRED_PROVIDER_CODE,
                "enabled": True,
                "configured": True,
                "healthy": True,
                "latency_ms": latency_ms,
                "message": "OK",
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {
                "provider_code": FRED_PROVIDER_CODE,
                "enabled": True,
                "configured": True,
                "healthy": False,
                "latency_ms": latency_ms,
                "message": str(exc),
            }

    async def get_series_metadata(self, series_id: str) -> FredSeriesMetadata:
        sid = normalize_series_id(series_id)
        data = await self.client.get_series(sid)
        seriess = data.get("seriess") or []
        if not seriess:
            raise ValueError(f"FRED series '{sid}' not found.")
        return parse_fred_series(seriess[0])

    async def search_series(
        self, *, search_text: str, limit: int = 25, offset: int = 0
    ) -> list[FredSeriesMetadata]:
        data = await self.client.search_series(
            search_text=search_text, limit=limit, offset=offset
        )
        return [parse_fred_series(item) for item in (data.get("seriess") or [])]

    async def get_observations(
        self,
        *,
        series_id: str,
        observation_start: date | None = None,
        observation_end: date | None = None,
        realtime_start: date | None = None,
        realtime_end: date | None = None,
        units: str = "lin",
        frequency: str | None = None,
        aggregation_method: str | None = None,
        output_type: int = 1,
        limit: int = 10000,
        offset: int = 0,
    ) -> FredObservationsPage:
        sid = normalize_series_id(series_id)
        data = await self.client.get_series_observations(
            series_id=sid,
            observation_start=observation_start.isoformat() if observation_start else None,
            observation_end=observation_end.isoformat() if observation_end else None,
            realtime_start=realtime_start.isoformat() if realtime_start else None,
            realtime_end=realtime_end.isoformat() if realtime_end else None,
            units=units,
            frequency=frequency,
            aggregation_method=aggregation_method,
            output_type=output_type,
            limit=limit,
            offset=offset,
        )
        rt_start = date.fromisoformat(data["realtime_start"]) if data.get("realtime_start") else datetime.now(timezone.utc).date()
        rt_end = date.fromisoformat(data["realtime_end"]) if data.get("realtime_end") else datetime.now(timezone.utc).date()
        obs_items = [
            parse_fred_observation(
                item,
                series_id=sid,
                default_realtime_start=rt_start,
                default_realtime_end=rt_end,
            )
            for item in (data.get("observations") or [])
        ]
        return FredObservationsPage(
            series_id=sid,
            realtime_start=rt_start,
            realtime_end=rt_end,
            units=str(data.get("units", units)),
            output_type=int(data.get("output_type", output_type)),
            count=int(data.get("count", len(obs_items))),
            offset=int(data.get("offset", offset)),
            limit=int(data.get("limit", limit)),
            observations=obs_items,
        )

    async def get_vintage_dates(
        self, *, series_id: str, limit: int = 100, offset: int = 0
    ) -> list[date]:
        sid = normalize_series_id(series_id)
        data = await self.client.get_series_vintagedates(
            series_id=sid, limit=limit, offset=offset
        )
        return [date.fromisoformat(d) for d in (data.get("vintage_dates") or [])]

    async def get_releases(self, *, limit: int = 50, offset: int = 0) -> list[FredReleaseItem]:
        data = await self.client.get_releases(limit=limit, offset=offset)
        return [
            FredReleaseItem(
                id=int(r["id"]),
                name=str(r["name"]),
                press_release=r.get("press_release"),
                link=r.get("link"),
                realtime_start=date.fromisoformat(r["realtime_start"]) if r.get("realtime_start") else None,
                realtime_end=date.fromisoformat(r["realtime_end"]) if r.get("realtime_end") else None,
            )
            for r in (data.get("releases") or [])
        ]

    async def get_sources(self, *, limit: int = 50, offset: int = 0) -> list[FredSourceItem]:
        data = await self.client.get_sources(limit=limit, offset=offset)
        return [
            FredSourceItem(id=int(s["id"]), name=str(s["name"]), link=s.get("link"))
            for s in (data.get("sources") or [])
        ]

    async def get_tags(self, *, limit: int = 50, offset: int = 0) -> list[FredTagItem]:
        data = await self.client.get_tags(limit=limit, offset=offset)
        return [
            FredTagItem(
                name=str(t["name"]),
                group_id=t.get("group_id"),
                popularity=t.get("popularity"),
                series_count=t.get("series_count"),
            )
            for t in (data.get("tags") or [])
        ]

