"""Stock intelligence: figures from filings, honest specialists, a Jury that weighs them, and a history."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.fundamental.llm.base import BaseLocalLLMProvider
from app.fundamental.llm.registry import LocalLLMRegistry
from app.fundamental.llm.schemas import LLMHealthStatus, LocalLLMConfig
from app.fundamental.llm.service import LocalAIGatewayService
from app.fundamental.models import FundamentalResearchRun
from app.intelligence.jury import deliberate
from app.intelligence.models import StockIntelligenceReport
from app.intelligence.schemas import EvidenceKind, EvidencePoint, SpecialistFinding, SpecialistRole, Stance, Verdict
from app.intelligence.service import StockIntelligenceService
from app.main import create_app
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.timeseries.models import MarketCandle
from app.sec_edgar.models import SecCompany, SecCompanyTicker, SecFiling, SecXbrlFact
from app.sec_edgar.updates import _ciks_with_new_reports
from tests.conftest import make_test_policy_service
from tests.test_institutional_surveillance import TEST_PG_URL
from tests.test_owner_only_access import _settings

NOW = datetime.now(timezone.utc)
YEAR = NOW.year - 1  # The newest finished financial year.
# Per year, oldest first: revenue, gross profit, operating profit, net profit, operating cash flow.
GOOD = [(800, 400, 160, 120, 150), (900, 455, 185, 140, 170), (1000, 510, 210, 160, 190), (1120, 575, 240, 185, 220)]


async def _seed_company(s, *, exchange="NASDAQ", years=GOOD) -> tuple[str, str, int]:
    symbol, cik = f"T{uuid4().hex[:7].upper()}", str(uuid4().int)[:10]
    venue = await s.scalar(select(Exchange).where(Exchange.exchange_code == exchange))
    if venue is None:
        market, currency = ("INDIA", "INR") if exchange == "NSE" else ("UNITED_STATES", "USD")
        venue = Exchange(
            exchange_code=exchange, exchange_name=exchange, market=market, country="X", timezone="UTC", currency=currency
        )
        s.add(venue)
        await s.flush()
    inst = Instrument(
        exchange_id=venue.id, market=venue.market, asset_class="EQUITY", symbol=symbol, trading_symbol=symbol,
        currency=venue.currency, name="Test Company",
    )
    s.add_all([inst, SecCompany(cik=cik, company_name="Test Company")])
    await s.flush()
    s.add(SecCompanyTicker(cik=cik, ticker=symbol, exchange=exchange))
    for n, (rev, gross, ebit, net, cfo) in enumerate(years):
        year = YEAR - len(years) + 1 + n
        start, end, filed = date(year, 1, 1), date(year, 12, 31), min(date(year + 1, 2, 1), NOW.date())
        spans = {
            "RevenueFromContractWithCustomerExcludingAssessedTax": rev, "GrossProfit": gross,
            "OperatingIncomeLoss": ebit, "NetIncomeLoss": net, "NetCashProvidedByUsedInOperatingActivities": cfo,
            "PaymentsToAcquirePropertyPlantAndEquipment": 40, "InterestExpense": 10, "IncomeTaxExpenseBenefit": ebit // 5,
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": ebit - 10,
        }
        instants = {
            "Assets": 1500, "AssetsCurrent": 600, "LiabilitiesCurrent": 300, "StockholdersEquity": 900,
            "LongTermDebtNoncurrent": 200, "LongTermDebtCurrent": 25, "CashAndCashEquivalentsAtCarryingValue": 250,
            "AccountsReceivableNetCurrent": 100 + n, "CommonStockSharesOutstanding": 100,
        }
        for concept, value in {**spans, **instants}.items():
            first = start if concept in spans else None
            s.add(
                SecXbrlFact(
                    cik=cik, accession_number=f"A{n}", taxonomy="us-gaap", concept=concept,
                    unit="shares" if "Shares" in concept else "USD", period_key=f"{first or 'instant'}:{end}",
                    value=Decimal(value), start_date=first, end_date=end, filed_date=filed,
                )
            )
    await s.commit()
    return symbol, cik, inst.id


def _filing(cik: str, form: str, items: list[str], days_ago: int = 5) -> SecFiling:
    return SecFiling(
        accession_number=uuid4().hex[:20], cik=cik, form_type=form, items=items,
        filing_date=NOW.date() - timedelta(days=days_ago), filing_url="https://www.sec.gov/x",
    )


@pytest.fixture
async def db():
    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: list[tuple[str, int]] = []
    yield SimpleNamespace(factory=factory, made=made)
    async with factory() as s:
        for cik, inst in made:
            for model in (StockIntelligenceReport, FundamentalResearchRun, MarketCandle):
                await s.execute(delete(model).where(model.instrument_id == inst))
            await s.execute(delete(SecXbrlFact).where(SecXbrlFact.cik == cik))
            await s.execute(delete(SecFiling).where(SecFiling.cik == cik))
            await s.execute(delete(SecCompanyTicker).where(SecCompanyTicker.cik == cik))
            await s.execute(delete(SecCompany).where(SecCompany.cik == cik))
            await s.execute(delete(Instrument).where(Instrument.id == inst))
        await s.commit()
    await engine.dispose()


def _by_role(report):
    return {f.role: f for f in report.specialists}


async def test_a_report_uses_the_filed_figures_and_keeps_a_history(db) -> None:
    svc = StockIntelligenceService(policy_service=make_test_policy_service(["ALPACA"]))
    user, other = uuid4(), uuid4()
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
        args = {"exchange": "NASDAQ", "symbol": symbol, "session": s, "is_owner": True}
        first = await svc.evaluate(owner_user_id=user, **args)

        # Checked by hand: 1120/1000-1 = 12%; 240/1120 = 21.4286%; debt 225/900 = 0.25; 220/185 = 1.1892.
        m = first.key_metrics
        assert m["REVENUE_GROWTH"] == 12.0
        assert m["DEBT_TO_EQUITY"] == 0.25
        assert m["CFO_TO_PAT"] == 1.1892
        roles = _by_role(first)
        assert roles[SpecialistRole.FINANCIAL_STATEMENT].stance == Stance.FAVOURABLE
        assert roles[SpecialistRole.BUSINESS_MOAT].stance == Stance.FAVOURABLE
        assert all(p.source == "SEC filings" for p in roles[SpecialistRole.FINANCIAL_STATEMENT].points)
        # No price, trades, peers or economic data: those specialists must say so instead of guessing.
        for role in (
            SpecialistRole.VALUATION_CAPITAL, SpecialistRole.INSTITUTIONAL_ACTIVITY,
            SpecialistRole.PEER_COMPETITIVE, SpecialistRole.MACRO_SECTOR,
        ):
            assert roles[role].stance == Stance.NO_OPINION and roles[role].score is None and roles[role].missing
        assert first.coverage < 100 and first.thesis_change is None

        # Nothing changed: the same report, no new history row.
        again = await svc.evaluate(owner_user_id=user, **args)
        assert again.report_id == first.report_id
        assert len(await svc.history(exchange="NASDAQ", symbol=symbol, owner_user_id=user, session=s)) == 1

        # The company withdraws its accounts. The Jury must notice, say so and never stay favourable.
        s.add(_filing(cik, "8-K", ["4.02"]))
        await s.flush()
        after = await svc.evaluate(owner_user_id=user, **args)
        assert after.report_id != first.report_id
        assert after.verdict != Verdict.FAVOURABLE and after.red_flags
        assert after.thesis_change.previous_report_id == first.report_id
        assert any("New red flag" in c for c in after.thesis_change.changes)
        assert after.score < first.score

        # Reports are private.
        assert await svc.get_latest(exchange="NASDAQ", symbol=symbol, owner_user_id=other, session=s) is None
        await s.rollback()


async def test_restricted_prices_are_used_only_for_the_owner(db) -> None:
    svc = StockIntelligenceService(policy_service=make_test_policy_service([]))
    # Alpaca is approved for the owner's use but not for showing results to others.
    registry = svc.policy.registry
    record = registry.get("ALPACA")
    registry.register(
        record.model_copy(update={"authorization_status": type(record.authorization_status).APPROVED}),
        actor="test", reason="test", replace=True,
    )
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
        s.add(
            MarketCandle(
                instrument_id=inst, timeframe="1d", open_time=NOW - timedelta(days=2), close_time=NOW - timedelta(days=1),
                provider_code="ALPACA", open=20, high=21, low=19, close=Decimal("18.5"), base_volume=1, quote_volume=1,
                trade_count=1, exchange_code="NASDAQ", original_symbol=symbol,
            )
        )
        await s.flush()
        args = {"exchange": "NASDAQ", "symbol": symbol, "session": s}
        owner = await svc.evaluate(owner_user_id=uuid4(), is_owner=True, **args)
        viewer = await svc.evaluate(owner_user_id=uuid4(), is_owner=False, **args)
        assert owner.key_metrics["PE_RATIO"] == 10.0  # 18.5 / (185 / 100)
        assert "PE_RATIO" not in viewer.key_metrics
        assert _by_role(viewer)[SpecialistRole.VALUATION_CAPITAL].stance == Stance.NO_OPINION
        await s.rollback()


async def test_a_stock_without_data_gets_no_verdict(db) -> None:
    svc = StockIntelligenceService(policy_service=make_test_policy_service([]))
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s, exchange="NSE", years=[])
        db.made.append((cik, inst))
        report = await svc.evaluate(exchange="NSE", symbol=symbol, session=s, owner_user_id=uuid4(), is_owner=True)
        assert report.verdict == Verdict.NOT_ENOUGH_EVIDENCE and report.score is None
        assert len(report.missing) == 9
        await s.rollback()


async def test_debt_counts_when_a_company_reports_only_long_term_debt(db) -> None:
    svc = StockIntelligenceService(policy_service=make_test_policy_service([]))
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
        await s.execute(delete(SecXbrlFact).where(SecXbrlFact.cik == cik, SecXbrlFact.concept == "LongTermDebtCurrent"))
        report = await svc.evaluate(
            exchange="NASDAQ", symbol=symbol, session=s, owner_user_id=uuid4(), is_owner=True
        )
        assert report.key_metrics["DEBT_TO_EQUITY"] == 0.2222  # 200 / 900
        assert "The share price was not judged" in report.summary
        await s.rollback()


def _finding(role: SpecialistRole, score: float | None, confidence: float = 80, flags=()) -> SpecialistFinding:
    stance = Stance.NO_OPINION if score is None else Stance.FAVOURABLE if score >= 20 else Stance.UNFAVOURABLE if score <= -20 else Stance.NEUTRAL
    point = EvidencePoint(text=f"{role} point", effect=(score or 0) / 100, max_effect=1, kind=EvidenceKind.MEASURED, source="t")
    return SpecialistFinding(
        role=role, title=role.value, stance=stance, score=score, confidence=confidence if score is not None else 0,
        points=[point], red_flags=list(flags),
    )


def test_the_jury_reports_disagreement_and_lowers_its_confidence() -> None:
    R = SpecialistRole
    agree = deliberate([_finding(r, 60) for r in R])
    pro = {R.FINANCIAL_STATEMENT, R.VALUATION_CAPITAL, R.OWNERSHIP_GOVERNANCE, R.PEER_COMPETITIVE}  # About half the weight.
    split = deliberate([_finding(r, 60 if r in pro else -60) for r in R])
    assert agree.verdict == Verdict.FAVOURABLE and not agree.conflicts and agree.dissent is None
    assert split.verdict == Verdict.MIXED and split.conflicts and split.dissent
    assert split.confidence < 0.7 * agree.confidence

    # Strong trading activity alone can never make a verdict.
    alone = deliberate([_finding(r, 100 if r == R.INSTITUTIONAL_ACTIVITY else None) for r in R])
    assert alone.verdict == Verdict.NOT_ENOUGH_EVIDENCE and alone.score is None
    flagged = deliberate([_finding(r, 60, flags=["Accounts withdrawn."] if r == R.FORENSIC_RISK else ()) for r in R])
    assert flagged.verdict == Verdict.MIXED


class _FakeModel(BaseLocalLLMProvider):
    provider_code = "ollama"

    def __init__(self, text: str) -> None:
        self.text = text

    async def health_check(self) -> LLMHealthStatus:
        return LLMHealthStatus(provider_code="ollama", model_name="fake", available=True, message="ok")

    async def generate_raw(self, **_) -> str:
        return json.dumps({"text": self.text})


@pytest.mark.parametrize(
    ("answer", "kept"),
    [("Revenue grew and debt is low.", True), ("Revenue will reach 9999 next year.", False)],
)
async def test_the_local_model_cannot_add_numbers(db, answer, kept) -> None:
    registry = LocalLLMRegistry()
    registry.register(_FakeModel(answer), default=True)
    gateway = LocalAIGatewayService(config=LocalLLMConfig(), registry=registry)
    svc = StockIntelligenceService(policy_service=make_test_policy_service([]), local_ai=gateway)
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
        args = {"exchange": "NASDAQ", "symbol": symbol, "session": s, "owner_user_id": uuid4(), "is_owner": True}
        plain = await svc.evaluate(**args)
        told = await svc.evaluate(use_local_ai=True, **args)
        assert (told.narrative.text == answer) is kept
        assert (told.verdict, told.score) == (plain.verdict, plain.score)  # The text never changes the verdict.
        await s.rollback()


async def test_figures_are_loaded_only_after_a_new_financial_report(db) -> None:
    async with db.factory() as s:
        _, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
        s.add(_filing(cik, "10-K", [], days_ago=400))
        await s.flush()
        assert await _ciks_with_new_reports(s, [cik]) == []
        s.add(_filing(cik, "10-Q", [], days_ago=0))
        await s.execute(update(SecXbrlFact).where(SecXbrlFact.cik == cik).values(filed_date=NOW.date() - timedelta(days=9)))
        assert await _ciks_with_new_reports(s, [cik]) == [cik]
        await s.rollback()


async def test_the_api_judges_watchlist_stocks(db) -> None:
    async with db.factory() as s:
        symbol, cik, inst = await _seed_company(s)
        db.made.append((cik, inst))
    with TestClient(create_app(_settings())) as client:
        assert client.get("/api/v1/intelligence/stocks/NASDAQ/NOSUCHSTOCK").status_code == 404
        url = f"/api/v1/intelligence/stocks/NASDAQ/{symbol}"
        assert client.get(url).json() == {"report": None}
        wl = client.get("/api/v1/surveillance/watchlists").json()["items"][0]["id"]
        added = client.post(
            f"/api/v1/surveillance/watchlists/{wl}/items",
            json={"symbol": symbol, "exchange": "NASDAQ", "market": "UNITED_STATES"},
        ).json()
        report = client.post(f"{url}/evaluate").json()["report"]
        assert len(report["specialists"]) == 9 and "not financial advice" in report["notice"]
        assert client.get(f"{url}/history").json()["total"] == 1
        row = next(i for i in client.get("/api/v1/intelligence/stocks").json()["items"] if i["symbol"] == symbol)
        assert row["report"]["verdict"] == report["verdict"]
        client.delete(f"/api/v1/surveillance/watchlists/{wl}/items/{added['id']}")
    async with db.factory() as s:
        assert await s.scalar(
            select(func.count()).select_from(FundamentalResearchRun).where(FundamentalResearchRun.instrument_id == inst)
        ) == 1
