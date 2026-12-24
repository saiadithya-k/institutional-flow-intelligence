# M3.1 — Fundamental Intelligence Data Foundation

## 1. Overview
Milestone **M3.1** establishes the database schema, domain contracts, zero-cost-first NSE/BSE public corporate disclosures provider adapter, event integration, entitlement/isolation enforcement, and `/api/v1/fundamentals/` read APIs for the M3 Fundamental Intelligence Engine.

M3.1 implements the data foundation and contracts only (8 `FundamentalSpecialistRole`s plus separate `FundamentalJuryRole.PERMANENT_JURY`) without prematurely implementing M3.2 calculators, M3.3 LLM Gateway, or the specialist/Jury agents.

---

## 2. Database Schema (`0022_fundamental_core`, revising `0021_historical_replay`)
All company and instrument entities reuse existing `instruments.id` (`ON DELETE RESTRICT`) without duplicating `Exchange` or `Instrument`:

1. `fundamental_sources` (`FundamentalSource`) — Registered sources with `is_free_tier`, `availability_status`, and `access_notes`.
2. `fundamental_companies` (`FundamentalCompany`) — Linked 1:1 to `instruments.id`, storing `isin`, `cin`, `nse_symbol`, `bse_scrip_code`, `sector`, `industry`, `data_classification`, `access_scope`.
3. `fundamental_filings` (`FundamentalFiling`) — Exchange filings/announcements with `uq_fundamental_filing_src_doc` duplicate prevention and full source provenance (`source_url`, `source_name`, `document_hash`, `publication_date`, `retrieval_timestamp`, `extraction_status`, `verification_status`).
4. `fundamental_filing_documents` (`FundamentalFilingDocument`) — Per-filing documents/sections (`page_count`, `relevant_section`, `document_hash`).
5. `fundamental_financial_periods` (`FundamentalFinancialPeriod`) — Unique `(company_id, period_type, financial_year, fiscal_quarter, accounting_scope)` supporting `ANNUAL` and `QUARTERLY`, `CONSOLIDATED` and `STANDALONE`.
6. `fundamental_financial_facts` (`FundamentalFinancialFact`) — Non-destructive revisioned facts (`revision_status` = `ORIGINAL`/`RESTATED`/`SUPERSEDED`, `revision_number`, `supersedes_fact_id`), preserving historical values.
7. `fundamental_shareholding_snapshots` (`FundamentalShareholdingSnapshot`) — Quarterly `promoter_pct`, `promoter_pledge_pct`, `fii_pct`, `dii_pct`, `public_pct`, `other_pct`, `total_shares` with provenance.
8. `fundamental_material_events` (`FundamentalMaterialEvent`) — Corporate announcements and material events with deduplicated `document_identifier`.
9. `fundamental_research_runs` (`FundamentalResearchRun`) — Tracks M3 research runs across the 8 `FundamentalSpecialistRole`s plus separate `FundamentalJuryRole.PERMANENT_JURY`.

---

## 3. NSE/BSE Provider Adapter (`backend/app/market_data/providers/nse/`)
- `NseBsePublicProvider` implements `MarketDataProvider` (`provider_code = "nse_bse_public"`) and is registered in `ProviderEntitlementRegistry` as `NSE_BSE_PUBLIC` (`APPROVED`, `PUBLIC`, `allowed_redistribution=False`).
- `NseBseAccessGate` enforces polite request spacing and records HTTP 301/401/403/429 restrictions cleanly (`ExchangeAvailabilityReport`) without bypassing anti-bot controls, authentication, or paid restrictions.

---

## 4. Event Integration & APIs
- **Events (`backend/app/agent_framework/events.py`, stream `ifi:stream:fundamental.events`):**
  - `fundamental.filing.received`
  - `fundamental.financials.updated`
  - `fundamental.shareholding.updated`
  - `fundamental.material_event.detected`
- **API Endpoints (`backend/app/fundamental/api/routes.py`, prefix `/api/v1/fundamentals`):**
  - `GET /api/v1/fundamentals/health`
  - `GET /api/v1/fundamentals/companies`
  - `GET /api/v1/fundamentals/companies/{instrument_id}`
  - `GET /api/v1/fundamentals/companies/{instrument_id}/filings`
  - `GET /api/v1/fundamentals/companies/{instrument_id}/financials`
  - `GET /api/v1/fundamentals/companies/{instrument_id}/shareholding`
  - `GET /api/v1/fundamentals/companies/{instrument_id}/announcements`
  - `PERSONAL_RESTRICTED` / non-`PUBLIC` records are strictly excluded from these endpoints.
