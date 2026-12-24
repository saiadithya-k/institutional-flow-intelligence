"""Derived macroeconomic metrics calculated strictly from validated raw observations."""

from datetime import date, datetime, timezone
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.macro.repository import MacroRepository


class DerivedMetricPoint(BaseModel):
    """Calculated macroeconomic indicator point with full provenance."""

    metric_name: str
    source_series: list[str]
    formula: str
    observation_date: date
    source_observation_dates: dict[str, str]
    calculated_at: datetime
    value: Decimal
    units: str
    is_calculated: bool = True
    data_quality_status: str = "VALIDATED"


class MacroDerivedMetricsService:
    """Computes derived macro metrics without look-ahead bias or frequency fabrication."""

    def __init__(self, session: AsyncSession) -> None:
        self.repo = MacroRepository(session)

    async def yield_curve_spread(
        self, *, start_date: date | None = None, end_date: date | None = None
    ) -> list[DerivedMetricPoint]:
        """DGS10 - DGS2 aligned strictly on matching observation dates."""
        d10 = await self.repo.list_non_missing_asc(
            series_id="DGS10", start_date=start_date, end_date=end_date
        )
        d2 = await self.repo.list_non_missing_asc(
            series_id="DGS2", start_date=start_date, end_date=end_date
        )
        by_date_2 = {obs.observation_date: obs for obs in d2}
        now = datetime.now(timezone.utc)
        results: list[DerivedMetricPoint] = []
        for obs10 in d10:
            obs2 = by_date_2.get(obs10.observation_date)
            if obs2 is None or obs10.value is None or obs2.value is None:
                continue
            results.append(
                DerivedMetricPoint(
                    metric_name="yield_curve_spread_10y_2y",
                    source_series=["DGS10", "DGS2"],
                    formula="DGS10 - DGS2",
                    observation_date=obs10.observation_date,
                    source_observation_dates={
                        "DGS10": obs10.observation_date.isoformat(),
                        "DGS2": obs2.observation_date.isoformat(),
                    },
                    calculated_at=now,
                    value=(obs10.value - obs2.value).quantize(Decimal("0.0001")),
                    units="Percentage Points",
                )
            )
        return results

    async def period_change(
        self,
        *,
        metric_name: str,
        series_id: str,
        units: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[DerivedMetricPoint]:
        """Period-over-period difference (current - prior observation)."""
        rows = await self.repo.list_non_missing_asc(
            series_id=series_id, start_date=start_date, end_date=end_date
        )
        now = datetime.now(timezone.utc)
        results: list[DerivedMetricPoint] = []
        for idx in range(1, len(rows)):
            prev = rows[idx - 1]
            curr = rows[idx]
            if prev.value is None or curr.value is None:
                continue
            results.append(
                DerivedMetricPoint(
                    metric_name=metric_name,
                    source_series=[series_id],
                    formula=f"{series_id}(t) - {series_id}(t-1)",
                    observation_date=curr.observation_date,
                    source_observation_dates={
                        "current": curr.observation_date.isoformat(),
                        "previous": prev.observation_date.isoformat(),
                    },
                    calculated_at=now,
                    value=(curr.value - prev.value).quantize(Decimal("0.0001")),
                    units=units,
                )
            )
        return results

    async def monthly_yoy_pct(
        self,
        *,
        metric_name: str,
        series_id: str,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[DerivedMetricPoint]:
        """Year-over-year percentage change matching exact (year - 1, month)."""
        rows = await self.repo.list_non_missing_asc(
            series_id=series_id, start_date=start_date, end_date=end_date
        )
        by_ym = {(r.observation_date.year, r.observation_date.month): r for r in rows}
        now = datetime.now(timezone.utc)
        results: list[DerivedMetricPoint] = []
        for curr in rows:
            prev = by_ym.get((curr.observation_date.year - 1, curr.observation_date.month))
            if prev is None or prev.value is None or prev.value <= 0 or curr.value is None:
                continue
            yoy = ((curr.value / prev.value) - Decimal("1")) * Decimal("100")
            results.append(
                DerivedMetricPoint(
                    metric_name=metric_name,
                    source_series=[series_id],
                    formula=f"(({series_id}(t) / {series_id}(t-12m)) - 1) * 100",
                    observation_date=curr.observation_date,
                    source_observation_dates={
                        "current": curr.observation_date.isoformat(),
                        "prior_year": prev.observation_date.isoformat(),
                    },
                    calculated_at=now,
                    value=yoy.quantize(Decimal("0.0001")),
                    units="Percent YoY",
                )
            )
        return results

    async def gdp_qoq_growth(
        self, *, start_date: date | None = None, end_date: date | None = None
    ) -> list[DerivedMetricPoint]:
        """Quarter-over-quarter percentage change for GDPC1."""
        rows = await self.repo.list_non_missing_asc(
            series_id="GDPC1", start_date=start_date, end_date=end_date
        )
        now = datetime.now(timezone.utc)
        results: list[DerivedMetricPoint] = []
        for idx in range(1, len(rows)):
            prev = rows[idx - 1]
            curr = rows[idx]
            if prev.value is None or prev.value <= 0 or curr.value is None:
                continue
            pct = ((curr.value / prev.value) - Decimal("1")) * Decimal("100")
            results.append(
                DerivedMetricPoint(
                    metric_name="gdp_qoq_growth_pct",
                    source_series=["GDPC1"],
                    formula="((GDPC1(q) / GDPC1(q-1)) - 1) * 100",
                    observation_date=curr.observation_date,
                    source_observation_dates={
                        "current": curr.observation_date.isoformat(),
                        "previous": prev.observation_date.isoformat(),
                    },
                    calculated_at=now,
                    value=pct.quantize(Decimal("0.0001")),
                    units="Percent QoQ",
                )
            )
        return results

    async def compute_all(
        self, *, start_date: date | None = None, end_date: date | None = None
    ) -> dict[str, list[DerivedMetricPoint]]:
        """Compute all supported derived macroeconomic metrics."""
        return {
            "yield_curve_spread_10y_2y": await self.yield_curve_spread(
                start_date=start_date, end_date=end_date
            ),
            "fed_funds_rate_change": await self.period_change(
                metric_name="fed_funds_rate_change",
                series_id="DFF",
                units="Percentage Points",
                start_date=start_date,
                end_date=end_date,
            ),
            "cpi_yoy_pct": await self.monthly_yoy_pct(
                metric_name="cpi_yoy_pct",
                series_id="CPIAUCSL",
                start_date=start_date,
                end_date=end_date,
            ),
            "pce_yoy_pct": await self.monthly_yoy_pct(
                metric_name="pce_yoy_pct",
                series_id="PCEPI",
                start_date=start_date,
                end_date=end_date,
            ),
            "unemployment_rate_change": await self.period_change(
                metric_name="unemployment_rate_change",
                series_id="UNRATE",
                units="Percentage Points",
                start_date=start_date,
                end_date=end_date,
            ),
            "gdp_qoq_growth_pct": await self.gdp_qoq_growth(
                start_date=start_date, end_date=end_date
            ),
        }

