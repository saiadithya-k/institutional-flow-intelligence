"""Comprehensive tests for M3.1 Fundamental Intelligence Data Foundation."""

from datetime import date, datetime, timezone
from decimal import Decimal
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest
from redis.asyncio import from_url as redis_from_url
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.entitlements.enums import AuthorizationStatus, DataAccessScope, DataClassification
from app.entitlements.policy import DataAccessDeniedError, DataAccessPolicyService
from app.entitlements.registry import ProviderEntitlementRegistry, seed_default_entitlements
from app.events_backbone.service import EventBackboneService
from app.fundamental import (
    AccountingScope,
    ExtractionStatus,
    FactRevisionStatus,
    FilingType,
    FundamentalCompany,
    FundamentalCompanySchema,
    FundamentalDataService,
    FundamentalFiling,
    FundamentalFilingDocument,
    FundamentalFilingDocumentSchema,
    FundamentalFilingSchema,
    FundamentalFinancialFact,
    FundamentalFinancialFactSchema,
    FundamentalFinancialPeriod,
    FundamentalFinancialPeriodSchema,
    FundamentalJuryRole,
    FundamentalMaterialEvent,
    FundamentalMaterialEventSchema,
    FundamentalResearchRun,
    FundamentalResearchRunSchema,
    FundamentalShareholdingSnapshot,
    FundamentalShareholdingSnapshotSchema,
    FundamentalSource,
    FundamentalSourceSchema,
    FundamentalSpecialistRole,
    PeriodType,
    VerificationStatus,
)
from app.main import create_app
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.providers.nse import NseBsePublicProvider

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")


def _policy(*, approve_nse_bse: bool = True) -> DataAccessPolicyService:
    reg = seed_default_entitlements(ProviderEntitlementRegistry())
    if not approve_nse_bse:
        reg.revoke("NSE_BSE_PUBLIC", actor="pytest", reason="test revoke")
    return DataAccessPolicyService(reg)


def test_specialist_and_jury_contract_and_schema_validation() -> None:
    # 8 specialists PLUS separate Permanent Jury
    assert len(list(FundamentalSpecialistRole)) == 8
    assert FundamentalJuryRole.PERMANENT_JURY.value == "permanent_jury"
    assert FundamentalJuryRole.PERMANENT_JURY.value not in {
        r.value for r in FundamentalSpecialistRole
    }

    # Period validation
    with pytest.raises(ValueError, match="period_start"):
        FundamentalFinancialPeriodSchema(
            company_id=1,
            instrument_id=1,
            period_type=PeriodType.ANNUAL,
            financial_year="FY2025",
            fiscal_quarter="FY",
            period_start=date(2025, 4, 1),
            period_end=date(2024, 3, 31),
            accounting_scope=AccountingScope.CONSOLIDATED,
            source_filing_id=1,
        )
    with pytest.raises(ValueError, match="QUARTERLY"):
        FundamentalFinancialPeriodSchema(
            company_id=1,
            instrument_id=1,
            period_type=PeriodType.QUARTERLY,
            financial_year="FY2025",
            fiscal_quarter="FY",
            period_start=date(2024, 4, 1),
            period_end=date(2024, 6, 30),
            accounting_scope=AccountingScope.CONSOLIDATED,
            source_filing_id=1,
        )

    # Shareholding sum validation (> 100.5%)
    with pytest.raises(ValueError, match="exceed 100%"):
        FundamentalShareholdingSnapshotSchema(
            company_id=1,
            instrument_id=1,
            source_filing_id=1,
            as_of_date=date(2025, 9, 30),
            quarter_label="Q2FY26",
            promoter_pct=Decimal("70.0"),
            public_pct=Decimal("35.0"),
            source_url="https://www.bseindia.com/",
            source_name="BSE",
            publication_date=date(2025, 10, 15),
        )


@pytest.mark.asyncio
async def test_nse_bse_provider_records_blocks_without_bypass() -> None:
    async def _handler(request: httpx.Request) -> httpx.Response:
        if "nseindia.com" in str(request.url):
            return httpx.Response(403, text="Forbidden")
        return httpx.Response(
            200,
            json={
                "Table": [
                    {
                        "NEWSID": "bse-ann-001",
                        "HEADLINE": "Kalyan Jewellers Q2 FY26 Financial Results",
                        "NEWS_DT": "2025-11-10T18:00:00",
                    }
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    provider = NseBsePublicProvider(client=client)
    provider.gate.min_interval_seconds = 0.0

    nse_rep = await provider.probe_nse_corporate_endpoint(symbol="KALYANKJIL")
    assert nse_rep.available is False
    assert nse_rep.status_code == 403
    assert "no anti-bot bypass" in (nse_rep.limitation_reason or "")

    items, bse_rep = await provider.fetch_bse_announcements(
        scrip_code="543278",
        symbol="KALYANKJIL",
        from_date=date(2025, 11, 1),
        to_date=date(2025, 11, 15),
    )
    assert bse_rep.available is True
    assert len(items) == 1
    assert items[0].document_identifier == "bse-ann-001"
    await client.aclose()


@pytest.mark.asyncio
async def test_kalyan_jewellers_db_persistence_revisions_events_isolation_and_api() -> None:
    engine = create_async_engine(TEST_PG_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    redis = redis_from_url(TEST_REDIS_URL, decode_responses=True)
    stream_name = "ifi:stream:fundamental.events"
    await redis.delete(stream_name)

    async with session_factory() as session:
        # Ensure NSE exchange and Kalyan Jewellers Instrument exist (reusing Instrument Master)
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
                Instrument.symbol == "KALYANKJIL",
            )
        )
        created_inst = False
        if kj_inst is None:
            kj_inst = Instrument(
                exchange_id=nse_exch.id,
                market="INDIA",
                asset_class="EQUITY",
                symbol="KALYANKJIL",
                trading_symbol="KALYANKJIL-EQ",
                name="Kalyan Jewellers India Limited",
                isin="INE303R01014",
                currency="INR",
            )
            session.add(kj_inst)
            await session.commit()
            await session.refresh(kj_inst)
            created_inst = True

        # Also a second instrument marked PERSONAL_RESTRICTED to verify API isolation
        priv_inst = await session.scalar(
            select(Instrument).where(
                Instrument.exchange_id == nse_exch.id,
                Instrument.symbol == "TESTPRIV",
            )
        )
        created_priv = False
        if priv_inst is None:
            priv_inst = Instrument(
                exchange_id=nse_exch.id,
                market="INDIA",
                asset_class="EQUITY",
                symbol="TESTPRIV",
                trading_symbol="TESTPRIV-EQ",
                name="Private Restricted Test",
                currency="INR",
            )
            session.add(priv_inst)
            await session.commit()
            await session.refresh(priv_inst)
            created_priv = True

        # Fail-closed entitlement check
        revoked_svc = FundamentalDataService(policy_service=_policy(approve_nse_bse=False), session=session)
        with pytest.raises(DataAccessDeniedError):
            await revoked_svc.list_companies()

        policy = _policy(approve_nse_bse=True)
        backbone = EventBackboneService(redis_client=redis, policy_service=policy, session=session)
        svc = FundamentalDataService(policy_service=policy, session=session, event_backbone=backbone)

        src = await svc.register_source(
            FundamentalSourceSchema(
                source_code=f"bse_public_test_{uuid4().hex[:6]}",
                source_name="BSE India Official Disclosures",
                base_url="https://api.bseindia.com",
                is_free_tier=True,
            )
        )
        comp = await svc.upsert_company(
            FundamentalCompanySchema(
                instrument_id=kj_inst.id,
                isin="INE303R01014",
                nse_symbol="KALYANKJIL",
                bse_scrip_code="543278",
                company_name="Kalyan Jewellers India Limited",
                sector="Consumer Cyclical",
                industry="Jewelry",
            )
        )
        priv_comp = await svc.upsert_company(
            FundamentalCompanySchema(
                instrument_id=priv_inst.id,
                nse_symbol="TESTPRIV",
                company_name="Private Restricted Co",
                data_classification=DataClassification.PERSONAL_RESTRICTED,
                access_scope=DataAccessScope.PERSONAL,
            )
        )

        # Filing + duplicate filing prevention
        doc_id = f"KJ-Q2FY26-{uuid4().hex[:6]}"
        filing_req = FundamentalFilingSchema(
            company_id=comp.id,
            instrument_id=kj_inst.id,
            source_id=src.id,
            filing_type=FilingType.QUARTERLY_RESULT,
            exchange_code="BSE",
            document_identifier=doc_id,
            title="Kalyan Jewellers Q2 FY26 Financial Results",
            publication_date=date(2025, 11, 10),
            source_url="https://api.bseindia.com/test",
            source_name="BSE India",
            extraction_status=ExtractionStatus.EXTRACTED,
            verification_status=VerificationStatus.VERIFIED,
        )
        filing, created1 = await svc.ingest_filing(filing_req)
        filing_dup, created2 = await svc.ingest_filing(filing_req)
        assert created1 is True and created2 is False and filing.id == filing_dup.id

        await svc.add_filing_document(
            FundamentalFilingDocumentSchema(
                filing_id=filing.id,
                document_name="results.pdf",
                document_type="PDF",
                source_url="https://api.bseindia.com/test.pdf",
                relevant_section="Consolidated Statement of Profit & Loss",
            )
        )

        # Quarterly Consolidated + Annual Standalone periods & non-destructive fact revision
        q_period = await svc.get_or_create_period(
            FundamentalFinancialPeriodSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                period_type=PeriodType.QUARTERLY,
                financial_year="FY2026",
                fiscal_quarter="Q2",
                period_start=date(2025, 7, 1),
                period_end=date(2025, 9, 30),
                accounting_scope=AccountingScope.CONSOLIDATED,
                source_filing_id=filing.id,
            )
        )
        a_period = await svc.get_or_create_period(
            FundamentalFinancialPeriodSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                period_type=PeriodType.ANNUAL,
                financial_year="FY2025",
                fiscal_quarter="FY",
                period_start=date(2024, 4, 1),
                period_end=date(2025, 3, 31),
                accounting_scope=AccountingScope.STANDALONE,
                source_filing_id=filing.id,
            )
        )

        f1 = await svc.record_financial_fact(
            FundamentalFinancialFactSchema(
                period_id=q_period.id,
                instrument_id=kj_inst.id,
                concept="REVENUE_FROM_OPERATIONS",
                label="Revenue from Operations",
                period_type=PeriodType.QUARTERLY,
                financial_year="FY2026",
                period_start=date(2025, 7, 1),
                period_end=date(2025, 9, 30),
                value=Decimal("6065.48"),
                accounting_scope=AccountingScope.CONSOLIDATED,
                source_filing_id=filing.id,
                publication_date=date(2025, 11, 10),
                source_url="https://api.bseindia.com/test",
                source_name="BSE India",
                verification_status=VerificationStatus.VERIFIED,
            )
        )
        f2 = await svc.record_financial_fact(
            FundamentalFinancialFactSchema(
                period_id=q_period.id,
                instrument_id=kj_inst.id,
                concept="REVENUE_FROM_OPERATIONS",
                label="Revenue from Operations",
                period_type=PeriodType.QUARTERLY,
                financial_year="FY2026",
                period_start=date(2025, 7, 1),
                period_end=date(2025, 9, 30),
                value=Decimal("6070.00"),  # Restated figure
                accounting_scope=AccountingScope.CONSOLIDATED,
                source_filing_id=filing.id,
                publication_date=date(2025, 11, 15),
                source_url="https://api.bseindia.com/test",
                source_name="BSE India",
            )
        )
        assert f2.revision_number == f1.revision_number + 1
        assert f2.revision_status == FactRevisionStatus.RESTATED.value
        assert f2.supersedes_fact_id == f1.id

        await svc.record_financial_fact(
            FundamentalFinancialFactSchema(
                period_id=a_period.id,
                instrument_id=kj_inst.id,
                concept="NET_PROFIT",
                period_type=PeriodType.ANNUAL,
                financial_year="FY2025",
                period_start=date(2024, 4, 1),
                period_end=date(2025, 3, 31),
                value=Decimal("596.00"),
                accounting_scope=AccountingScope.STANDALONE,
                source_filing_id=filing.id,
                publication_date=date(2025, 5, 15),
                source_url="https://api.bseindia.com/test",
                source_name="BSE India",
            )
        )

        await svc.record_shareholding(
            FundamentalShareholdingSnapshotSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                source_filing_id=filing.id,
                as_of_date=date(2025, 9, 30),
                quarter_label="Q2FY26",
                promoter_pct=Decimal("62.85"),
                promoter_pledge_pct=Decimal("0.00"),
                fii_pct=Decimal("16.40"),
                dii_pct=Decimal("10.20"),
                public_pct=Decimal("10.55"),
                source_url="https://api.bseindia.com/test",
                source_name="BSE India",
                publication_date=date(2025, 10, 18),
            )
        )

        await svc.record_material_event(
            FundamentalMaterialEventSchema(
                company_id=comp.id,
                instrument_id=kj_inst.id,
                source_filing_id=filing.id,
                event_category="FINANCIAL_RESULTS",
                headline="Kalyan Jewellers Q2 FY26 Results Approved",
                publication_date=date(2025, 11, 10),
                source_url="https://api.bseindia.com/test",
                source_name="BSE India",
                document_identifier=f"ev-{doc_id}",
            )
        )

        await svc.create_research_run(
            FundamentalResearchRunSchema(instrument_id=kj_inst.id, trigger_source="pytest")
        )

        # Verify Redis stream received idempotent events
        assert await redis.xlen(stream_name) >= 4

        # API endpoints verification + personal isolation
        app = create_app(
            Settings(
                DATABASE_URL=TEST_PG_URL,
                REDIS_URL=TEST_REDIS_URL,
                ENABLE_LIVE_TRADING=False,
            )
        )
        with TestClient(app) as client:
            assert client.get("/api/v1/fundamentals/health").status_code == 200
            comps = client.get("/api/v1/fundamentals/companies").json()
            assert any(c["instrument_id"] == kj_inst.id for c in comps["items"])
            assert all(c["instrument_id"] != priv_inst.id for c in comps["items"])
            assert client.get(f"/api/v1/fundamentals/companies/{priv_inst.id}").status_code == 404
            assert client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}").status_code == 200
            assert len(client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}/filings").json()["items"]) >= 1
            assert len(client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}/financials").json()["items"]) >= 3
            assert len(client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}/shareholding").json()["items"]) >= 1
            assert len(client.get(f"/api/v1/fundamentals/companies/{kj_inst.id}/announcements").json()["items"]) >= 1

        # Cleanup test rows
        await session.execute(delete(FundamentalResearchRun).where(FundamentalResearchRun.instrument_id == kj_inst.id))
        await session.execute(delete(FundamentalMaterialEvent).where(FundamentalMaterialEvent.company_id == comp.id))
        await session.execute(delete(FundamentalShareholdingSnapshot).where(FundamentalShareholdingSnapshot.company_id == comp.id))
        await session.execute(delete(FundamentalFinancialFact).where(FundamentalFinancialFact.instrument_id == kj_inst.id))
        await session.execute(delete(FundamentalFinancialPeriod).where(FundamentalFinancialPeriod.company_id == comp.id))
        await session.execute(delete(FundamentalFilingDocument).where(FundamentalFilingDocument.filing_id == filing.id))
        await session.execute(delete(FundamentalFiling).where(FundamentalFiling.company_id == comp.id))
        await session.execute(delete(FundamentalCompany).where(FundamentalCompany.id.in_([comp.id, priv_comp.id])))
        await session.execute(delete(FundamentalSource).where(FundamentalSource.id == src.id))
        if created_inst:
            await session.execute(delete(Instrument).where(Instrument.id == kj_inst.id))
        if created_priv:
            await session.execute(delete(Instrument).where(Instrument.id == priv_inst.id))
        await session.commit()

    await redis.delete(stream_name)
    await redis.aclose()
    await engine.dispose()
