"""Database, ingestion, ownership analytics, Redis, and /api/v1/sec API tests."""

from datetime import date
from decimal import Decimal
import os
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent_framework.events import EventType
from app.core.config import Settings
from app.main import create_app
from app.market_data.providers.sec_edgar.client import SecEdgarClient
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.sec_edgar.ingestion import SecEventPublisher
from app.sec_edgar.models import (
    Sec13FHolding,
    SecCompany,
    SecCompanyTicker,
    SecFiling,
    SecFilingDocument,
    SecFilingIngestionRun,
    SecInsiderTransaction,
    SecOwnershipDisclosure,
    SecXbrlFact,
)
from tests.conftest import make_test_policy_service

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)


async def test_sec_event_publisher_handles_redis_outage() -> None:
    """SecEventPublisher degrades cleanly when Redis is unavailable."""
    failing = AsyncMock()
    failing.xadd = AsyncMock(side_effect=ConnectionError("Redis offline"))
    pub = SecEventPublisher(
        failing,
        max_retries=0,
        policy_service=make_test_policy_service(),
    )
    res = await pub.publish(
        event_type=EventType.SEC_FILING_DISCOVERED,
        correlation_id="s1",
        payload={"cik": "0000320193"},
    )
    assert res is None
    assert pub.failed_count == 1


@pytest.fixture
async def sec_api_client() -> TestClient:
    """Yield TestClient with mocked SEC EDGAR HTTP transport and PostgreSQL cleanup."""
    xml_13f = """<?xml version="1.0" encoding="UTF-8"?>
    <informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
      <infoTable>
        <nameOfIssuer>APPLE INC</nameOfIssuer>
        <titleOfClass>COM</titleOfClass>
        <cusip>037833100</cusip>
        <value>200000</value>
        <shrsOrPrnAmt><sshPrnamt>1500</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
      </infoTable>
    </informationTable>"""

    xml_form4 = """<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerCik>0000320193</issuerCik><issuerName>Apple Inc.</issuerName></issuer>
      <reportingOwner>
        <reportingOwnerId><rptOwnerCik>0001214156</rptOwnerCik><rptOwnerName>Cook Timothy D</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isOfficer>1</isOfficer></reportingOwnerRelationship>
      </reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-12-01</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>100</value></transactionShares>
            <transactionPricePerShare><value>230.00</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/files/company_tickers.json":
            return httpx.Response(
                200,
                json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}},
            )
        if p == "/submissions/CIK0000320193.json":
            return httpx.Response(
                200,
                json={
                    "cik": "320193",
                    "name": "Apple Inc.",
                    "sic": "3571",
                    "tickers": ["AAPL"],
                    "exchanges": ["Nasdaq"],
                    "filings": {
                        "recent": {
                            "accessionNumber": [
                                "0000320193-26-000001",
                                "0000320193-26-000002",
                                "0000320193-26-000003",
                            ],
                            "form": ["13F-HR", "4", "SC 13G"],
                            "filingDate": ["2026-11-14", "2026-12-02", "2026-12-05"],
                            "reportDate": ["2026-09-30", "2026-12-01", "2026-12-01"],
                            "primaryDocument": ["infotable.xml", "form4.xml", "sc13g.txt"],
                        },
                        "files": [],
                    },
                },
            )
        if p == "/api/xbrl/companyfacts/CIK0000320193.json":
            return httpx.Response(
                200,
                json={
                    "cik": 320193,
                    "facts": {
                        "us-gaap": {
                            "Revenues": {
                                "label": "Revenues",
                                "units": {
                                    "USD": [
                                        {
                                            "end": "2026-09-30",
                                            "val": 400000000,
                                            "accn": "0000320193-26-000001",
                                            "fy": 2026,
                                            "fp": "FY",
                                            "filed": "2026-11-14",
                                        },
                                        {
                                            "end": "2026-09-30",
                                            "val": 405000000,
                                            "accn": "0000320193-26-000002",
                                            "fy": 2026,
                                            "fp": "FY",
                                            "filed": "2026-12-02",
                                        },
                                    ]
                                },
                            }
                        }
                    },
                },
            )
        if p.endswith("/infotable.xml"):
            return httpx.Response(200, text=xml_13f)
        if p.endswith("/form4.xml"):
            return httpx.Response(200, text=xml_form4)
        if p.endswith("/sc13g.txt"):
            return httpx.Response(
                200,
                text="CUSIP 037833100 Aggregate Amount Beneficially Owned 500,000 (5.2%)",
            )
        return httpx.Response(404, json={})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL="redis://localhost:6379/0",
        SEC_EDGAR_ENABLED=True,
        SEC_EDGAR_USER_AGENT="IFI/0.1",
        SEC_EDGAR_CONTACT_EMAIL="ops@example.org",
    )
    app = create_app(settings=settings)
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    with TestClient(app) as client:
        app.state.sec_edgar_provider = SecEdgarProvider(
            settings=settings,
            client=SecEdgarClient(
                user_agent="IFI/0.1",
                contact_email="ops@example.org",
                http_client=mock_http,
            ),
        )
        yield client

    await mock_http.aclose()

    engine = create_async_engine(TEST_PG_URL)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await session.execute(delete(Sec13FHolding))
        await session.execute(delete(SecInsiderTransaction))
        await session.execute(delete(SecOwnershipDisclosure))
        await session.execute(delete(SecFilingDocument))
        await session.execute(delete(SecXbrlFact))
        await session.execute(delete(SecFiling))
        await session.execute(delete(SecCompanyTicker))
        await session.execute(delete(SecFilingIngestionRun))
        await session.execute(delete(SecCompany))
        await session.commit()
    await engine.dispose()


def test_sec_edgar_end_to_end_filings_xbrl_and_ownership(sec_api_client: TestClient) -> None:
    """Verify companies, filings, XBRL restatement, 13F, 13G, Form 4, and validation errors."""
    assert sec_api_client.get("/api/v1/sec/health").json()["healthy"] is True
    assert sec_api_client.get("/api/v1/sec/providers").status_code == 200

    c_sync = sec_api_client.post("/api/v1/sec/sync/companies", json={"limit": 10})
    assert c_sync.status_code == 201
    assert c_sync.json()["records_inserted"] == 1

    f_sync = sec_api_client.post(
        "/api/v1/sec/sync/filings",
        json={"ciks": ["320193"], "sync_xbrl": True},
    )
    assert f_sync.status_code == 201

    o_sync = sec_api_client.post(
        "/api/v1/sec/sync/ownership",
        json={"cik": "0000320193"},
    )
    assert o_sync.status_code == 201
    assert o_sync.json()["records_inserted"] == 3  # 1 13F + 1 Form4 + 1 13G

    assert sec_api_client.get("/api/v1/sec/companies/320193").status_code == 200
    assert sec_api_client.get("/api/v1/sec/companies/0000320193/filings").json()["total"] == 3
    assert sec_api_client.get("/api/v1/sec/filings/0000320193-26-000001").status_code == 200
    assert sec_api_client.get("/api/v1/sec/filings/0000320193-26-000001/documents").status_code == 200

    facts = sec_api_client.get("/api/v1/sec/companies/320193/facts/us-gaap/Revenues").json()
    assert len(facts) == 2
    assert any(f["is_restated"] is True for f in facts)

    managers = sec_api_client.get("/api/v1/sec/ownership/13f/managers").json()
    assert managers[0]["manager_cik"] == "0000320193"
    assert sec_api_client.get("/api/v1/sec/ownership/13f/holdings").json()["total"] == 1
    assert sec_api_client.get("/api/v1/sec/ownership/13d-g").json()["total"] == 1
    assert sec_api_client.get("/api/v1/sec/insider-transactions").json()["total"] == 1
    assert sec_api_client.get("/api/v1/sec/sync-runs").json()["total"] == 3

    # Validation checks
    assert sec_api_client.get("/api/v1/sec/companies/BAD_CIK").status_code == 422
    assert sec_api_client.get("/api/v1/sec/filings/BAD_ACC").status_code == 422

