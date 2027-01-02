"""Collects the stored evidence about one stock. It reads the database only and never calls a provider."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import DataAccessPolicyService
from app.fundamental.calculators.base import FactInput
from app.fundamental.calculators.registry import FundamentalAnalysisResult, FundamentalCalculationEngine
from app.fundamental.enums import AccountingScope, FactRevisionStatus, PeriodType, VerificationStatus
from app.fundamental.models import (
    FundamentalCompany,
    FundamentalFinancialFact,
    FundamentalFinancialPeriod,
    FundamentalMaterialEvent,
    FundamentalShareholdingSnapshot,
)
from app.intelligence.sec_facts import ALL_TAGS, build_fact_inputs
from app.macro.models import MacroObservation
from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.flow.models import TradeFlowObservation
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.timeseries.models import MarketCandle
from app.sec_edgar.models import (
    SecCompanyTicker,
    SecFiling,
    SecInsiderTransaction,
    SecOwnershipDisclosure,
    SecXbrlFact,
)
from app.surveillance.schemas import ValidatedStockSignal

NEWS_DAYS = 90
INSIDER_DAYS = 180


@dataclass
class Dossier:
    instrument_id: int
    symbol: str
    exchange: str
    market: str
    currency: str
    asset_class: str
    now: datetime
    name: str | None = None
    sector_id: str | None = None
    sector: str | None = None
    analysis: FundamentalAnalysisResult | None = None
    financials_source: str | None = None
    price: Decimal | None = None
    price_at: datetime | None = None
    price_source: str | None = None
    shareholding: list[FundamentalShareholdingSnapshot] = field(default_factory=list)
    events: list[FundamentalMaterialEvent] = field(default_factory=list)
    filings: list[SecFiling] = field(default_factory=list)
    has_sec_company: bool = False
    insider_trades: list[SecInsiderTransaction] = field(default_factory=list)
    large_holders: list[SecOwnershipDisclosure] = field(default_factory=list)
    macro: dict[str, tuple[date, float]] = field(default_factory=dict)
    macro_year_ago: dict[str, float] = field(default_factory=dict)
    peers: list[dict[str, float]] = field(default_factory=list)
    activity: ValidatedStockSignal | None = None

    def metrics(self) -> dict[str, float]:
        """Newest value of each calculated metric. Annual figures come first, then the last twelve months."""
        if self.analysis is None:
            return {}
        out: dict[str, float] = {}
        for group in (self.analysis.ttm_metrics, self.analysis.annual_metrics):
            for m in group:
                if m.value is not None:
                    out[m.metric_id] = float(m.value)
        return out


def may_use(policy: DataAccessPolicyService | None, provider: str, *, is_owner: bool) -> bool:
    """Personal-use data (Binance, Alpaca) may feed a report only for the owner."""
    if policy is None:
        return False
    if not policy.check_access(provider, DataPurpose.ANALYTICS, DataAccessScope.TEAM, record_metrics=False).allowed:
        return False
    record = policy.registry.get(provider)
    return is_owner or bool(record and (record.allowed_team_display or record.allowed_derived_team_display))


class DossierBuilder:
    def __init__(self, session: AsyncSession, policy: DataAccessPolicyService | None) -> None:
        self.session = session
        self.policy = policy

    async def find_instrument(self, *, exchange: str, symbol: str) -> tuple[Instrument, Exchange] | None:
        row = (
            await self.session.execute(
                select(Instrument, Exchange)
                .join(Exchange, Instrument.exchange_id == Exchange.id)
                .where(
                    Exchange.exchange_code == exchange.strip().upper(),
                    Instrument.symbol == symbol.strip().upper(),
                )
                .order_by(Instrument.asset_class.desc(), Instrument.id)
                .limit(1)
            )
        ).first()
        return (row[0], row[1]) if row else None

    async def build(
        self, instrument: Instrument, exchange: Exchange, *, now: datetime, is_owner: bool
    ) -> Dossier:
        d = Dossier(
            instrument_id=instrument.id,
            symbol=instrument.symbol,
            exchange=exchange.exchange_code,
            market=str(exchange.market),
            currency=instrument.currency.upper(),
            asset_class=instrument.asset_class,
            name=instrument.name,
            now=now,
        )
        await self._sector(d)
        await self._price(d, is_owner=is_owner)
        await self._financials(d)
        await self._disclosures(d)
        await self._macro(d)
        return d

    async def _sector(self, d: Dossier) -> None:
        c = MarketSectorClassification
        row = (
            await self.session.execute(
                select(c.sector_id, c.sector_name)
                .where(
                    c.instrument_id == d.instrument_id,
                    c.is_active.is_(True),
                    c.effective_from <= d.now,
                    or_(c.effective_to.is_(None), c.effective_to > d.now),
                )
                .order_by(c.effective_from.desc())
                .limit(1)
            )
        ).first()
        if row:
            d.sector_id, d.sector = row

    async def _price(self, d: Dossier, *, is_owner: bool) -> None:
        """Newest closed candle or accepted trade from a provider that may be used here."""
        since = d.now - timedelta(days=10)
        sources = (
            (
                MarketCandle.close, MarketCandle.close_time, MarketCandle.provider_code, MarketCandle.instrument_id,
                MarketCandle.validation_status == "VALIDATED",
            ),
            (
                TradeFlowObservation.trade_price, TradeFlowObservation.source_timestamp,
                TradeFlowObservation.provider_code, TradeFlowObservation.instrument_id,
                TradeFlowObservation.validation_status.in_(("ACCEPTED", "ACCEPTED_WITH_WARNINGS")),
            ),
        )
        found = []
        for price, at, provider, inst, usable in sources:
            found += (
                await self.session.execute(
                    select(price, at, provider)
                    .where(inst == d.instrument_id, usable, at >= since, at <= d.now)
                    .distinct(provider)
                    .order_by(provider, at.desc())
                )
            ).all()
        for price, at, provider in sorted(found, key=lambda f: f[1], reverse=True):
            if may_use(self.policy, provider, is_owner=is_owner):
                d.price, d.price_at, d.price_source = price, at, provider
                return

    async def _cik(self, d: Dossier) -> str | None:
        if d.market != "UNITED_STATES":
            return None
        return await self.session.scalar(
            select(SecCompanyTicker.cik)
            .where(SecCompanyTicker.ticker == d.symbol, SecCompanyTicker.is_active.is_(True))
            .limit(1)
        )

    async def _financials(self, d: Dossier) -> None:
        facts: list[FactInput] = []
        currency = d.currency
        company = await self.session.scalar(
            select(FundamentalCompany).where(
                FundamentalCompany.instrument_id == d.instrument_id,
                FundamentalCompany.data_classification == "PUBLIC",
            )
        )
        if company is not None:
            currency = company.currency
            quarters = dict(
                (
                    await self.session.execute(
                        select(FundamentalFinancialPeriod.id, FundamentalFinancialPeriod.fiscal_quarter).where(
                            FundamentalFinancialPeriod.instrument_id == d.instrument_id
                        )
                    )
                ).all()
            )
            rows = await self.session.scalars(
                select(FundamentalFinancialFact).where(
                    FundamentalFinancialFact.instrument_id == d.instrument_id,
                    FundamentalFinancialFact.publication_date <= d.now.date(),
                )
            )
            facts = [
                FactInput(
                    fact_id=f.id, source_filing_id=f.source_filing_id, instrument_id=f.instrument_id,
                    concept=f.concept, value=f.value, unit=f.unit, currency=f.currency,
                    period_type=PeriodType(f.period_type), financial_year=f.financial_year,
                    fiscal_quarter=quarters.get(f.period_id, "FY"), period_start=f.period_start,
                    period_end=f.period_end, accounting_scope=AccountingScope(f.accounting_scope),
                    revision_status=FactRevisionStatus(f.revision_status), revision_number=f.revision_number,
                    verification_status=VerificationStatus(f.verification_status),
                )
                for f in rows
            ]
            d.financials_source = "Exchange filings"
        cik = await self._cik(d)
        d.has_sec_company = cik is not None
        if not facts and cik is not None:
            rows = await self.session.scalars(
                select(SecXbrlFact).where(SecXbrlFact.cik == cik, SecXbrlFact.concept.in_(ALL_TAGS))
            )
            facts = build_fact_inputs(rows, instrument_id=d.instrument_id, as_of=d.now.date())
            currency = "USD"
            d.financials_source = "SEC filings"
        if facts:
            scopes = {f.accounting_scope for f in facts}
            d.analysis = FundamentalCalculationEngine().evaluate(
                instrument_id=d.instrument_id,
                facts=facts,
                accounting_scope=(
                    AccountingScope.CONSOLIDATED if AccountingScope.CONSOLIDATED in scopes else AccountingScope.STANDALONE
                ),
                expected_currency=currency,
                market_price=d.price if d.currency == currency else None,
                market_price_timestamp=d.price_at,
                as_of=d.now,
            )
        else:
            d.financials_source = None

    async def _disclosures(self, d: Dossier) -> None:
        today = d.now.date()
        d.shareholding = list(
            await self.session.scalars(
                select(FundamentalShareholdingSnapshot)
                .where(
                    FundamentalShareholdingSnapshot.instrument_id == d.instrument_id,
                    FundamentalShareholdingSnapshot.publication_date <= today,
                )
                .order_by(FundamentalShareholdingSnapshot.as_of_date.desc())
                .limit(5)
            )
        )
        d.events = list(
            await self.session.scalars(
                select(FundamentalMaterialEvent)
                .where(
                    FundamentalMaterialEvent.instrument_id == d.instrument_id,
                    FundamentalMaterialEvent.publication_date.between(today - timedelta(days=NEWS_DAYS), today),
                )
                .order_by(FundamentalMaterialEvent.publication_date.desc())
                .limit(50)
            )
        )
        cik = await self._cik(d)
        if cik is None:
            return
        d.filings = list(
            await self.session.scalars(
                select(SecFiling)
                .where(SecFiling.cik == cik, SecFiling.filing_date.between(today - timedelta(days=400), today))
                .order_by(SecFiling.filing_date.desc())
                .limit(300)
            )
        )
        d.insider_trades = list(
            await self.session.scalars(
                select(SecInsiderTransaction).where(
                    SecInsiderTransaction.issuer_cik == cik,
                    SecInsiderTransaction.transaction_date.between(today - timedelta(days=INSIDER_DAYS), today),
                    SecInsiderTransaction.is_derivative.is_(False),
                    SecInsiderTransaction.transaction_code.in_(("P", "S")),
                )
            )
        )
        d.large_holders = list(
            await self.session.scalars(
                select(SecOwnershipDisclosure)
                .where(SecOwnershipDisclosure.issuer_cik == cik, SecOwnershipDisclosure.filing_date <= today)
                .order_by(SecOwnershipDisclosure.filing_date.desc())
                .limit(20)
            )
        )

    async def _macro(self, d: Dossier) -> None:
        if d.market != "UNITED_STATES":
            return  # The stored economic series describe the United States only.
        for series in ("T10Y2Y", "DGS10", "FEDFUNDS", "UNRATE"):
            row = (
                await self.session.execute(
                    select(MacroObservation.observation_date, MacroObservation.value)
                    .where(
                        MacroObservation.series_id == series,
                        MacroObservation.value.is_not(None),
                        MacroObservation.observation_date <= d.now.date(),
                    )
                    .order_by(MacroObservation.observation_date.desc())
                    .limit(1)
                )
            ).first()
            if row is None or (d.now.date() - row[0]).days > 100:
                continue
            d.macro[series] = (row[0], float(row[1]))
            earlier = await self.session.scalar(
                select(MacroObservation.value)
                .where(
                    MacroObservation.series_id == series,
                    MacroObservation.value.is_not(None),
                    MacroObservation.observation_date <= row[0] - timedelta(days=360),
                )
                .order_by(MacroObservation.observation_date.desc())
                .limit(1)
            )
            if earlier is not None:
                d.macro_year_ago[series] = float(earlier)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
