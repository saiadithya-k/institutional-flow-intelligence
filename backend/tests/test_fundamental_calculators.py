"""Comprehensive tests for M3.2 Deterministic Financial Intelligence Engine."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from redis.asyncio import from_url as redis_from_url
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.events_backbone.service import EventBackboneService
from app.fundamental import (
    AccountingScope,
    FactRevisionStatus,
    FilingType,
    FundamentalCompany,
    FundamentalCompanySchema,
    FundamentalDataService,
    FundamentalFiling,
    FundamentalFilingSchema,
    FundamentalFinancialFact,
    FundamentalFinancialFactSchema,
    FundamentalFinancialPeriod,
    FundamentalFinancialPeriodSchema,
    FundamentalSource,
    FundamentalSourceSchema,
    PeriodType,
    VerificationStatus,
)
from app.fundamental.calculators import (
    FactInput,
    FundamentalCalculationEngine,
    MetricStatus,
    build_ttm_bundle,
    calculate_cash_flow,
    calculate_efficiency,
    calculate_leverage,
    calculate_liquidity,
    calculate_profitability,
    calculate_valuation,
    validate_and_build_period_bundles,
)
from app.main import create_app
from app.market_data.instruments.models import Exchange, Instrument

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _facts_from_dict(
    data: dict[str, Decimal],
    *,
    instrument_id: int = 1,
    period_type: PeriodType = PeriodType.ANNUAL,
    financial_year: str = "FY2025",
    fiscal_quarter: str = "FY",
    period_start: date = date(2024, 4, 1),
    period_end: date = date(2025, 3, 31),
    accounting_scope: AccountingScope = AccountingScope.CONSOLIDATED,
    unit: str = "INR_CRORES",
    currency: str = "INR",
    fact_offset: int = 1,
) -> list[FactInput]:
    out: list[FactInput] = []
    for idx, (concept, val) in enumerate(data.items(), start=fact_offset):
        out.append(
            FactInput(
                fact_id=idx,
                source_filing_id=10,
                instrument_id=instrument_id,
                concept=concept,
                value=val,
                unit=unit,
                currency=currency,
                period_type=period_type,
                financial_year=financial_year,
                fiscal_quarter=fiscal_quarter,
                period_start=period_start,
                period_end=period_end,
                accounting_scope=accounting_scope,
                verification_status=VerificationStatus.VERIFIED,
            )
        )
    return out


def test_all_formulas_and_edge_cases() -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    sample = {
        "REVENUE": Decimal("1000"),
        "COST_OF_GOODS_SOLD": Decimal("600"),
        "OPERATING_PROFIT": Decimal("200"),
        "DEPRECIATION_AMORTIZATION": Decimal("50"),
        "INTEREST_EXPENSE": Decimal("20"),
        "PROFIT_BEFORE_TAX": Decimal("180"),
        "TAX_EXPENSE": Decimal("45"),
        "NET_PROFIT": Decimal("135"),
        "TOTAL_ASSETS": Decimal("1000"),
        "CURRENT_ASSETS": Decimal("400"),
        "CASH_AND_EQUIVALENTS": Decimal("100"),
        "TRADE_RECEIVABLES": Decimal("150"),
        "INVENTORY": Decimal("100"),
        "CURRENT_LIABILITIES": Decimal("200"),
        "TRADE_PAYABLES": Decimal("100"),
        "TOTAL_EQUITY": Decimal("500"),
        "TOTAL_DEBT": Decimal("250"),
        "OPERATING_CASH_FLOW": Decimal("180"),
        "INVESTING_CASH_FLOW": Decimal("-80"),
        "FINANCING_CASH_FLOW": Decimal("-50"),
        "CAPEX": Decimal("60"),
    }
    bundles, qrep = validate_and_build_period_bundles(_facts_from_dict(sample), instrument_id=1)
    assert len(bundles) == 1
    assert qrep.completeness_pct == 100.0
    b = bundles[0]
    b.market_price = Decimal("100")
    b.market_price_timestamp = now
    b.shares_outstanding = Decimal("10")

    prof = {m.metric_id: m for m in calculate_profitability(b)}
    assert prof["GROSS_PROFIT_MARGIN"].value == Decimal("40.0000")
    assert prof["OPERATING_PROFIT_MARGIN"].value == Decimal("20.0000")
    assert prof["EBITDA_MARGIN"].value == Decimal("25.0000")
    assert prof["NET_PROFIT_MARGIN"].value == Decimal("13.5000")
    assert prof["ROE"].value == Decimal("27.0000")
    assert prof["ROA"].value == Decimal("13.5000")
    assert prof["ROCE"].value == Decimal("25.0000")  # 200 / (1000 - 200)
    assert prof["ROIC"].value == Decimal("23.0769")  # NOPAT=150, IC=250+500-100=650

    liq = {m.metric_id: m for m in calculate_liquidity(b)}
    assert liq["CURRENT_RATIO"].value == Decimal("2.0000")
    assert liq["QUICK_RATIO"].value == Decimal("1.5000")
    assert liq["CASH_RATIO"].value == Decimal("0.5000")

    lev = {m.metric_id: m for m in calculate_leverage(b)}
    assert lev["TOTAL_DEBT"].value == Decimal("250.0000")
    assert lev["NET_DEBT"].value == Decimal("150.0000")
    assert lev["DEBT_TO_EQUITY"].value == Decimal("0.5000")
    assert lev["INTEREST_COVERAGE"].value == Decimal("10.0000")
    assert lev["DEBT_TO_EBITDA"].value == Decimal("1.0000")

    eff = {m.metric_id: m for m in calculate_efficiency(b)}
    assert eff["ASSET_TURNOVER"].value == Decimal("1.0000")
    assert eff["DEBTOR_DAYS"].value == Decimal("54.7500")  # (150/1000)*365

    cf = {m.metric_id: m for m in calculate_cash_flow(b)}
    assert cf["FREE_CASH_FLOW"].value == Decimal("120.0000")
    assert cf["CFO_TO_PAT"].value == Decimal("1.3333")
    assert cf["CFO_MINUS_PAT"].value == Decimal("45.0000")

    val = {m.metric_id: m for m in calculate_valuation(b, as_of=now)}
    assert val["EPS"].value == Decimal("13.5000")
    assert val["BOOK_VALUE_PER_SHARE"].value == Decimal("50.0000")
    assert val["PB_RATIO"].value == Decimal("2.0000")

    # Stale price refused
    b.market_price_timestamp = now - timedelta(days=30)
    val_stale = {m.metric_id: m for m in calculate_valuation(b, as_of=now)}
    assert val_stale["PE_RATIO"].status == MetricStatus.REQUIRES_VERIFICATION
    assert val_stale["PE_RATIO"].value is None

    # Zero & negative denominators + missing inputs
    edge_facts = _facts_from_dict({
        "REVENUE": Decimal("0"),
        "NET_PROFIT": Decimal("10"),
        "TOTAL_EQUITY": Decimal("-50"),
    })
    eb, _ = validate_and_build_period_bundles(edge_facts, instrument_id=1)
    edge_prof = {m.metric_id: m for m in calculate_profitability(eb[0])}
    assert edge_prof["NET_PROFIT_MARGIN"].status == MetricStatus.INVALID_INCONSISTENT_INPUTS
    assert edge_prof["ROE"].status == MetricStatus.NOT_APPLICABLE
    assert edge_prof["ROA"].status == MetricStatus.UNAVAILABLE_MISSING_INPUTS
    assert edge_prof["ROA"].value is None

    # Unit & currency mismatch detection
    mismatch_facts = _facts_from_dict({"REVENUE": Decimal("100")}) + _facts_from_dict(
        {"NET_PROFIT": Decimal("10")}, currency="USD", unit="USD_MILLIONS", fact_offset=50
    )
    mb, mrep = validate_and_build_period_bundles(mismatch_facts, instrument_id=1, expected_currency="INR")
    assert mrep.currency_mismatches >= 1 and mrep.unit_mismatches >= 1
    mprof = {m.metric_id: m for m in calculate_profitability(mb[0])}
    assert mprof["NET_PROFIT_MARGIN"].status == MetricStatus.INVALID_INCONSISTENT_INPUTS


def test_ttm_restatements_consolidation_and_anomalies() -> None:
    # 4 contiguous quarters -> TTM sums flows and preserves latest balance-sheet snapshot
    q_dates = [
        ("FY2025", "Q4", date(2025, 1, 1), date(2025, 3, 31), Decimal("100"), Decimal("10"), Decimal("20"), Decimal("500")),
        ("FY2026", "Q1", date(2025, 4, 1), date(2025, 6, 30), Decimal("110"), Decimal("12"), Decimal("18"), Decimal("520")),
        ("FY2026", "Q2", date(2025, 7, 1), date(2025, 9, 30), Decimal("120"), Decimal("14"), Decimal("15"), Decimal("540")),
        ("FY2026", "Q3", date(2025, 10, 1), date(2025, 12, 31), Decimal("130"), Decimal("16"), Decimal("10"), Decimal("560")),
    ]
    q_facts: list[FactInput] = []
    fid = 1
    for fy, fq, ps, pe, rev, pat, cfo, eq in q_dates:
        q_facts.extend(
            _facts_from_dict(
                {
                    "REVENUE": rev,
                    "NET_PROFIT": pat,
                    "OPERATING_CASH_FLOW": cfo,
                    "TOTAL_EQUITY": eq,
                },
                period_type=PeriodType.QUARTERLY,
                financial_year=fy,
                fiscal_quarter=fq,
                period_start=ps,
                period_end=pe,
                fact_offset=fid,
            )
        )
        fid += 10

    # Add restated annual + standalone fact to verify isolation & restatement handling
    a_facts = _facts_from_dict(
        {
            "REVENUE": Decimal("400"),
            "OPERATING_PROFIT": Decimal("80"),
            "NET_PROFIT": Decimal("40"),
            "OPERATING_CASH_FLOW": Decimal("50"),
            "CAPEX": Decimal("70"),
            "TRADE_RECEIVABLES": Decimal("60"),
            "INVENTORY": Decimal("40"),
            "TOTAL_DEBT": Decimal("100"),
            "INTEREST_EXPENSE": Decimal("10"),
        },
        financial_year="FY2025",
        period_start=date(2024, 4, 1),
        period_end=date(2025, 3, 31),
        fact_offset=200,
    ) + _facts_from_dict(
        {
            "REVENUE": Decimal("500"),  # +25%
            "OPERATING_PROFIT": Decimal("60"),  # margin fell 20% -> 12%
            "NET_PROFIT": Decimal("55"),  # +37.5%
            "OPERATING_CASH_FLOW": Decimal("30"),  # fell 50 -> 30 (ANOM_REV_UP_CFO_DOWN)
            "CAPEX": Decimal("60"),  # 2nd consecutive negative FCF (ANOM_PERSISTENT_NEG_FCF)
            "TRADE_RECEIVABLES": Decimal("100"),  # +66.7% vs +25% rev (ANOM_PAT_UP_RECEIVABLES_SURGE)
            "INVENTORY": Decimal("70"),  # +75% vs +25% rev (ANOM_INVENTORY_OUTPACING_REV)
            "TOTAL_DEBT": Decimal("150"),  # debt up, ICR 8->3 (ANOM_DEBT_UP_ICR_DOWN)
            "INTEREST_EXPENSE": Decimal("20"),
        },
        financial_year="FY2026",
        period_start=date(2025, 4, 1),
        period_end=date(2026, 3, 31),
        fact_offset=300,
    ) + _facts_from_dict(
        {"REVENUE": Decimal("999")},  # Standalone should not mix into Consolidated
        financial_year="FY2026",
        accounting_scope=AccountingScope.STANDALONE,
        fact_offset=400,
    )

    engine = FundamentalCalculationEngine()
    res = engine.evaluate(
        instrument_id=1,
        facts=q_facts + a_facts,
        accounting_scope=AccountingScope.CONSOLIDATED,
    )
    ttm_map = {m.metric_id: m for m in res.ttm_metrics}
    assert ttm_map["ROE"].value is not None
    # TTM Revenue=460, PAT=52, Latest Equity=560 (NOT summed 2120!) -> ROE = (52/560)*100 = 9.2857
    assert ttm_map["ROE"].value == Decimal("9.2857")

    # <4 quarters produces empty TTM
    qb, _ = validate_and_build_period_bundles(q_facts[:12], instrument_id=1)
    assert build_ttm_bundle([b for b in qb if b.period_type == PeriodType.QUARTERLY]) is None

    rule_ids = {a.rule_id for a in res.anomalies}
    assert "ANOM_REV_UP_CFO_DOWN" in rule_ids
    assert "ANOM_PAT_UP_RECEIVABLES_SURGE" in rule_ids
    assert "ANOM_DEBT_UP_ICR_DOWN" in rule_ids
    assert "ANOM_INVENTORY_OUTPACING_REV" in rule_ids
    assert "ANOM_PERSISTENT_NEG_FCF" in rule_ids
    assert "ANOM_OPERATING_MARGIN_COMPRESSION" in rule_ids


@pytest.mark.asyncio
async def test_kalyan_jewellers_m32_db_events_and_apis() -> None:
    engine = create_async_engine(TEST_PG_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    stream_name = "ifi:stream:fundamental.events"
    await redis.delete(stream_name)

    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    policy = DataAccessPolicyService(reg)

    async with session_factory() as session:
        nse_exch = await session.scalar(select(Exchange).where(Exchange.exchange_code == "NSE"))
        if nse_exch is None:
            nse_exch = Exchange(
                exchange_code="NSE",
                exchange_name="National Stock Exchange of India",
                market="INDIA",
                country="IN",
                timezone="Asia/Kolkata",
                currency="INR",
            )
            session.add(nse_exch)
            await session.commit()
            await session.refresh(nse_exch)

        kj_inst = await session.scalar(
            select(Instrument).where(
                Instrument.exchange_id == nse_exch.id,
                Instrument.symbol == "KALYANKJIL_M32",
            )
        )
        if kj_inst is None:
            kj_inst = Instrument(
                exchange_id=nse_exch.id,
                market="INDIA",
                asset_class="EQUITY",
                symbol="KALYANKJIL_M32",
                trading_symbol="KALYANKJIL_M32-EQ",
                name="Kalyan Jewellers M3.2 Validation",
                isin="INE303R01014",
                currency="INR",
            )
            session.add(kj_inst)
            await session.commit()
            await session.refresh(kj_inst)

        backbone = EventBackboneService(redis_client=redis, policy_service=policy, session=session)
        svc = FundamentalDataService(policy_service=policy, session=session, event_backbone=backbone)

        src = await svc.register_source(
            FundamentalSourceSchema(
                source_code=f"bse_m32_{uuid4().hex[:6]}",
                source_name="BSE India Official",
                base_url="https://api.bseindia.com",
            )
        )
        comp = await svc.upsert_company(
            FundamentalCompanySchema(
                instrument_id=kj_inst.id,
                isin="INE303R01014",
                nse_symbol="KALYANKJIL",
                bse_scrip_code="543278",
                company_name="Kalyan Jewellers India Limited",
            )
        )
        filing, _ = await svc.ingest_filing(
            FundamentalFilingSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                source_id=src.id,
                filing_type=FilingType.ANNUAL_REPORT,
                exchange_code="BSE",
                document_identifier=f"KJ-AR-{uuid4().hex[:6]}",
                title="Kalyan Jewellers FY25 Annual Results",
                publication_date=date(2025, 5, 15),
                source_url="https://api.bseindia.com/kj",
                source_name="BSE India",
            )
        )
        p1 = await svc.get_or_create_period(
            FundamentalFinancialPeriodSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                period_type=PeriodType.ANNUAL,
                financial_year="FY2025",
                fiscal_quarter="FY",
                period_start=date(2024, 4, 1),
                period_end=date(2025, 3, 31),
                accounting_scope=AccountingScope.CONSOLIDATED,
                source_filing_id=filing.id,
            )
        )
        for concept, val in [
            ("REVENUE", Decimal("18548.00")),
            ("OPERATING_PROFIT", Decimal("1312.00")),
            ("NET_PROFIT", Decimal("596.00")),
            ("TOTAL_ASSETS", Decimal("12400.00")),
            ("TOTAL_EQUITY", Decimal("4188.00")),
            ("OPERATING_CASH_FLOW", Decimal("710.00")),
        ]:
            await svc.record_financial_fact(
                FundamentalFinancialFactSchema(
                    period_id=p1.id,
                    instrument_id=kj_inst.id,
                    concept=concept,
                    period_type=PeriodType.ANNUAL,
                    financial_year="FY2025",
                    period_start=date(2024, 4, 1),
                    period_end=date(2025, 3, 31),
                    value=val,
                    accounting_scope=AccountingScope.CONSOLIDATED,
                    source_filing_id=filing.id,
                    publication_date=date(2025, 5, 15),
                    source_url="https://api.bseindia.com/kj",
                    source_name="BSE India",
                    verification_status=VerificationStatus.VERIFIED,
                )
            )

        res = await svc.calculate_company_metrics(kj_inst.id, accounting_scope=AccountingScope.CONSOLIDATED)
        assert res is not None
        assert res.data_quality.completeness_pct == 100.0
        annual_map = {m.metric_id: m for m in res.annual_metrics}
        assert annual_map["ROE"].value is not None
        assert len(annual_map["ROE"].input_fact_ids) == 2

        # Idempotent recalculation emits only once per fact watermark
        before_len = await redis.xlen(stream_name)
        await svc.calculate_company_metrics(kj_inst.id, accounting_scope=AccountingScope.CONSOLIDATED)
        after_len = await redis.xlen(stream_name)
        assert after_len == before_len

        # API endpoints verification
        app = create_app(
            Settings(
                DATABASE_URL=TEST_PG_URL,
                REDIS_URL=TEST_REDIS_URL,
                ENABLE_LIVE_TRADING=False,
            )
        )
        with TestClient(app) as client:
            for suffix in ["metrics", "metrics/annual", "metrics/quarterly", "metrics/ttm", "trends", "anomalies", "data-quality"]:
                resp = client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}/{suffix}")
                assert resp.status_code == 200, f"{suffix} failed: {resp.text}"

        # Cleanup
        await session.execute(delete(FundamentalFinancialFact).where(FundamentalFinancialFact.instrument_id == kj_inst.id))
        await session.execute(delete(FundamentalFinancialPeriod).where(FundamentalFinancialPeriod.company_id == comp.id))
        await session.execute(delete(FundamentalFiling).where(FundamentalFiling.company_id == comp.id))
        await session.execute(delete(FundamentalCompany).where(FundamentalCompany.id == comp.id))
        await session.execute(delete(FundamentalSource).where(FundamentalSource.id == src.id))
        await session.execute(delete(Instrument).where(Instrument.id == kj_inst.id))
        await session.commit()

    await redis.delete(stream_name)
    await redis.aclose()
    await engine.dispose()
