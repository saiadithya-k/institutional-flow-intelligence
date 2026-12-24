"""Unit tests for SecEdgarClient, rate limiter, validators, and XML/XBRL parsers."""

import asyncio
from decimal import Decimal
import time

import httpx
import pytest

from app.core.config import Settings
from app.market_data.providers.sec_edgar.client import (
    SecEdgarClient,
    SecEdgarConfigurationError,
    SecEdgarRateLimitError,
)
from app.market_data.providers.sec_edgar.filing_parser import (
    parse_13f_information_table_xml,
    parse_form4_xml,
    parse_schedule_13dg_text,
)
from app.market_data.providers.sec_edgar.provider import SecEdgarProvider
from app.market_data.providers.sec_edgar.rate_limiter import SharedSecRateLimiter
from app.market_data.providers.sec_edgar.validators import (
    SecValidationError,
    accession_to_archive_path,
    build_filing_archive_url,
    normalize_cik,
    validate_accession_number,
)
from app.market_data.providers.sec_edgar.xbrl_parser import parse_company_facts


def test_cik_accession_and_archive_url_helpers() -> None:
    """CIK preserves leading zeros; accession dashes strip only for archive URLs."""
    assert normalize_cik(320193) == "0000320193"
    assert normalize_cik("CIK0000320193") == "0000320193"
    assert validate_accession_number("0000320193-24-000123") == "0000320193-24-000123"
    assert accession_to_archive_path("0000320193-24-000123") == "000032019324000123"
    assert (
        build_filing_archive_url(
            web_base_url="https://www.sec.gov",
            cik="0000320193",
            accession_number="0000320193-24-000123",
            primary_document="aapl-20240928.htm",
        )
        == "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
    )

    with pytest.raises(SecValidationError):
        normalize_cik("invalid")
    with pytest.raises(SecValidationError):
        validate_accession_number("bad-acc")


async def test_sec_user_agent_etag_cache_and_shared_rate_limiter() -> None:
    """User-Agent is required, ETag 304 serves cache, and shared limiter paces concurrent calls."""
    bad_client = SecEdgarClient(user_agent="", contact_email="")
    with pytest.raises(SecEdgarConfigurationError):
        await bad_client.get_company_tickers()
    await bad_client.aclose()

    seen_ua: list[str] = []
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        seen_ua.append(request.headers.get("User-Agent", ""))
        if request.headers.get("If-None-Match") == '"etag-1"':
            return httpx.Response(304)
        return httpx.Response(
            200,
            json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}},
            headers={"ETag": '"etag-1"'},
        )

    limiter = SharedSecRateLimiter(max_requests_per_second=10.0)
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = SecEdgarClient(
        user_agent="IFIResearchPlatform/0.1",
        contact_email="research@example.org",
        rate_limiter=limiter,
        http_client=http_client,
    )

    res1 = await client.get_company_tickers()
    res2 = await client.get_company_tickers()
    assert res1 == res2
    assert seen_ua[0] == "IFIResearchPlatform/0.1 (research@example.org)"
    assert limiter.cache_hits == 1

    # Shared limiter paces 3 concurrent acquisitions at ~0.1s intervals
    start = time.monotonic()
    await asyncio.gather(limiter.acquire(), limiter.acquire(), limiter.acquire())
    assert (time.monotonic() - start) >= 0.15
    await http_client.aclose()


async def test_sec_429_rate_limit_and_submissions_with_historical_files() -> None:
    """Submissions parser handles columnar arrays and historical files; 429 raises."""

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/submissions/CIK0000320193.json":
            return httpx.Response(
                200,
                json={
                    "cik": "320193",
                    "name": "Apple Inc.",
                    "sic": "3571",
                    "tickers": ["AAPL"],
                    "exchanges": ["Nasdaq"],
                    "formerNames": [{"name": "APPLE COMPUTER INC"}],
                    "filings": {
                        "recent": {
                            "accessionNumber": ["0000320193-24-000123"],
                            "form": ["10-K"],
                            "filingDate": ["2024-11-01"],
                            "reportDate": ["2024-09-28"],
                            "primaryDocument": ["aapl-20240928.htm"],
                        },
                        "files": [{"name": "CIK0000320193-submissions-001.json"}],
                    },
                },
            )
        if p == "/submissions/CIK0000320193-submissions-001.json":
            return httpx.Response(
                200,
                json={
                    "accessionNumber": ["0000320193-23-000106"],
                    "form": ["10-K/A"],
                    "filingDate": ["2023-11-15"],
                    "reportDate": ["2023-09-30"],
                    "primaryDocument": ["aapl-20230930.htm"],
                },
            )
        return httpx.Response(429, headers={"Retry-After": "30"})

    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://x:x@localhost:5432/x",
        REDIS_URL="redis://localhost:6379/0",
        SEC_EDGAR_ENABLED=True,
        SEC_EDGAR_USER_AGENT="IFI/0.1",
        SEC_EDGAR_CONTACT_EMAIL="ops@example.org",
        SEC_EDGAR_MAX_RETRIES=0,
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = SecEdgarClient(
        user_agent="IFI/0.1",
        contact_email="ops@example.org",
        max_retries=0,
        http_client=http_client,
    )
    provider = SecEdgarProvider(settings=settings, client=client)

    comp, filings = await provider.fetch_company_submissions(
        "320193", include_historical_files=True
    )
    assert comp.cik == "0000320193"
    assert len(comp.former_names) == 1
    assert len(filings) == 2
    assert filings[1].is_amendment is True

    with pytest.raises(SecEdgarRateLimitError):
        await client.get_company_facts("320193")
    await http_client.aclose()


def test_13f_form4_13dg_and_xbrl_parsers() -> None:
    """XML 13F, Form 4, 13D/G, and XBRL companyfacts parsers extract structured fields."""
    xml_13f = """<?xml version="1.0" encoding="UTF-8"?>
    <informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
      <infoTable>
        <nameOfIssuer>APPLE INC</nameOfIssuer>
        <titleOfClass>COM</titleOfClass>
        <cusip>037833100</cusip>
        <value>150000</value>
        <shrsOrPrnAmt><sshPrnamt>1000</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
        <investmentDiscretion>SOLE</investmentDiscretion>
        <votingAuthority><Sole>1000</Sole><Shared>0</Shared><None>0</None></votingAuthority>
      </infoTable>
    </informationTable>"""
    h = parse_13f_information_table_xml(xml_13f)
    assert len(h) == 1
    assert h[0].cusip == "037833100"
    assert h[0].value_reported == Decimal("150000")

    xml_form4 = """<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerCik>0000320193</issuerCik><issuerName>Apple Inc.</issuerName></issuer>
      <reportingOwner>
        <reportingOwnerId><rptOwnerCik>0001214156</rptOwnerCik><rptOwnerName>Cook Timothy D</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship>
      </reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-12-01</value></transactionDate>
          <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>5000</value></transactionShares>
            <transactionPricePerShare><value>230.50</value></transactionPricePerShare>
          </transactionAmounts>
          <postTransactionAmounts><sharesOwnedFollowingTransaction><value>100000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
          <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""
    txs = parse_form4_xml(xml_form4)
    assert len(txs) == 1
    assert txs[0].transaction_code == "S"
    assert txs[0].shares == Decimal("5000")

    disc = parse_schedule_13dg_text(
        "CUSIP No. 037833100 Aggregate Amount Beneficially Owned 1,250,000 (6.5%)",
        form_type="SC 13G",
        fallback_entity="Vanguard Group",
    )
    assert disc.cusip == "037833100"
    assert disc.ownership_percentage == Decimal("6.5")
    assert disc.extraction_status == "PARSED"

    facts = parse_company_facts(
        {
            "cik": 320193,
            "facts": {
                "us-gaap": {
                    "Revenues": {
                        "label": "Revenues",
                        "units": {
                            "USD": [
                                {
                                    "start": "2023-10-01",
                                    "end": "2024-09-28",
                                    "val": 391035000000,
                                    "accn": "0000320193-24-000123",
                                    "fy": 2024,
                                    "fp": "FY",
                                    "filed": "2024-11-01",
                                }
                            ]
                        },
                    }
                }
            },
        }
    )
    assert len(facts) == 1
    assert facts[0].taxonomy == "us-gaap"
    assert facts[0].value == Decimal("391035000000")

