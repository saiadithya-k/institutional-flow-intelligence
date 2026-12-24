# M2.2.4 — SEC EDGAR Company Filings & Institutional Ownership Disclosure Integration

**Provider Code:** `sec_edgar`  
**Contract:** `ReferenceDataProvider` (`backend/app/market_data/providers/reference.py`)  
**Default State:** Disabled (`SEC_EDGAR_ENABLED=false`)  
**Access Policy:** Public EDGAR endpoints (`https://data.sec.gov`, `https://www.sec.gov`); descriptive `User-Agent` + contact email required; **no filer submission APIs**.

---

## 1. Architecture Overview

```text
backend/app/
├── market_data/providers/sec_edgar/
│   ├── constants.py           # SEC_EDGAR_PROVIDER_CODE, Form 4 transaction codes
│   ├── rate_limiter.py        # SharedSecRateLimiter (<= 10 req/s ceiling, ETag/Last-Modified cache)
│   ├── validators.py          # 10-digit CIK normalization, dashed accession, CUSIP, FIGI
│   ├── schemas.py             # Submissions, XBRL, 13F, 13D/G, Form 4 schemas
│   ├── filing_parser.py       # Form 13F XML, Form 4 XML, Schedule 13D/13G parsers
│   ├── xbrl_parser.py         # /api/xbrl/companyfacts parser
│   ├── client.py              # Async SecEdgarClient (User-Agent guard, 304 cache, 429/Retry-After)
│   └── provider.py            # SecEdgarProvider(ReferenceDataProvider)
└── sec_edgar/
    ├── models.py              # 9 PostgreSQL tables (companies, tickers, filings, docs, XBRL, ownership, 13F, Form 4, runs)
    ├── repository.py          # Idempotent upserts & XBRL restatement detection
    ├── ingestion.py           # SecIngestionService & SecEventPublisher (Redis Streams)
    ├── ownership.py           # SecOwnershipAnalyticsService (13F rankings & QoQ inferred changes)
    ├── interfaces.py          # SecDisclosureConsumer distinguishing 4 institutional evidence classes
    ├── schemas.py             # API request/response models
    └── api/routes.py          # /api/v1/sec/* endpoints
```

---

## 2. User-Agent & Fair-Access Rules

- SEC fair-access maximum is **10 requests/second** across the entire application; IFI defaults to `SEC_EDGAR_MAX_REQUESTS_PER_SECOND=5.0` via `SharedSecRateLimiter`.
- Configure in `.env` before enabling (`SEC_EDGAR_ENABLED=true`):
  ```env
  SEC_EDGAR_ENABLED=true
  SEC_EDGAR_USER_AGENT=YourOrgName ResearchApp/1.0
  SEC_EDGAR_CONTACT_EMAIL=you@yourdomain.com
  ```
- Never invent a fake company or email in `User-Agent`.

---

## 3. Data Semantics & Evidence Classification

`InstitutionalEvidenceClass` (`backend/app/sec_edgar/interfaces.py`) strictly separates:

1. **Form 13F-HR / 13F-HR/A (`PERIODIC_13F_DISCLOSED_HOLDINGS`):** Periodic (generally quarterly) holdings snapshots. Filing date and report period are stored separately. QoQ comparisons are explicitly labeled `INFERRED_POSITION_CHANGE_FROM_13F` (not verified trades).
2. **Schedule 13D / 13G (`BENEFICIAL_OWNERSHIP_13DG`):** Beneficial ownership disclosures; unparseable documents are marked `INCOMPLETE` rather than silently succeeding.
3. **Form 4 (`FORM4_INSIDER_TRANSACTION`):** Corporate insider transactions preserving SEC transaction codes (`P`, `S`, `A`, `M`, `F`, etc.); never merged into 13F institutional holdings.
4. **10-K / 10-Q / 8-K & XBRL Facts:** Preserves taxonomy (`us-gaap`, `dei`), concept, unit, period, accession number, and `is_restated` flag without overwriting historical filing provenance.

---

## 4. API Endpoints (`/api/v1/sec`) & Redis Events

- **Endpoints:** `/health`, `/providers`, `/companies`, `/companies/{cik}`, `/companies/{cik}/filings`, `/filings/{accession_number}`, `/filings/{accession_number}/documents`, `/companies/{cik}/facts`, `/companies/{cik}/facts/{taxonomy}/{concept}`, `/ownership/13f/managers`, `/ownership/13f/holdings`, `/ownership/13f/changes`, `/ownership/13d-g`, `/insider-transactions`, `/sync-runs`, `POST /sync/companies`, `POST /sync/filings`, `POST /sync/ownership`.
- **Redis Streams Events:** `sec.company.discovered`, `sec.filing.discovered`, `sec.filing.ingested`, `sec.filing.updated`, `sec.xbrl.fact.received`, `sec.ownership.disclosed`, `sec.13f.holding.received`, `sec.insider.transaction.received`, `sec.extraction.failed`, `sec.sync.completed`, `sec.sync.failed`.

