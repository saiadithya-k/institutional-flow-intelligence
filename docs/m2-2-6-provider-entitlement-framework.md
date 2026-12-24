# M2.2.6 — Provider Entitlement & Data Access-Control Framework

**Last Policy Review Date:** 2026-12-12  
**Milestone Status:** Implemented (Backend + Tests + Migration)

## 1. Overview

The **Provider Entitlement & Data Access-Control Framework** enforces machine-readable data licensing, scope, and downstream usage restrictions across Institutional Flow Intelligence (IFI).

Default behavior is **fail-closed (DENY)** whenever an entitlement is missing, `UNVERIFIED`, `PENDING`, `EXPIRED`, `REVOKED`, `REJECTED`, or when the requested scope or purpose exceeds approved bounds.

---

## 2. Core Components

| Component | Module | Responsibility |
| :--- | :--- | :--- |
| Domain Enums | `backend/app/entitlements/enums.py` | `DataAccessScope`, `AuthorizationStatus`, `DataClassification`, `DataPurpose`, `EntitlementReasonCode` |
| SQLAlchemy Models | `backend/app/entitlements/models.py` | `ProviderEntitlement` (`provider_entitlements`) and `EntitlementAuditLog` (`entitlement_audit_log`) |
| Schemas | `backend/app/entitlements/schemas.py` | `ProviderEntitlementRecord`, `DataAccessContext`, `AccessDecision`, `DerivedOutputLineage`, sanitized API responses |
| Registry | `backend/app/entitlements/registry.py` | `ProviderEntitlementRegistry`, duplicate protection, revocation/expiry checks, audit history, `seed_default_entitlements()` |
| Policy Engine | `backend/app/entitlements/policy.py` | Fail-closed `DataAccessPolicyService` (`check_access`, `require_access`, `validate_data_flow`, `validate_derived_output`) |
| Read-Only API | `backend/app/entitlements/api/routes.py` | `GET /api/v1/entitlements`, `/{provider_code}`, `/{provider_code}/status`, `/{provider_code}/permissions` |
| Alembic Migration | `backend/alembic/versions/0007_provider_entitlements.py` | Creates `provider_entitlements` and `entitlement_audit_log` |

---

## 3. Critical Upstox Policy Boundary

Official references reviewed on **2026-12-12**:
- Upstox API Usage Policy: https://upstox.com/developer/api-documentation/api-usage-policy/
- Upstox Analytics Token Documentation: https://upstox.com/developer/api-documentation/analytics-token/

Key policy requirements enforced by IFI:
1. Individual Upstox API market data is restricted to the account holder's **own private use** (`PERSONAL` scope, `PERSONAL_RESTRICTED` classification).
2. Local storage, historical retention, personal backtesting, ML research, and personal paper trading are permitted **only** in an isolated personal environment for the individual account holder.
3. **Prohibited in shared IFI pipelines:**
   - Displaying Upstox market data to other users (`allowed_team_display=False`).
   - Redistribution (`allowed_redistribution=False`).
   - Displaying Upstox-derived analytics or rankings to a team (`allowed_derived_team_display=False`).
   - Exporting or commercializing Upstox data (`allowed_export=False`, `allowed_commercial_use=False`).
   - Publishing Upstox observations to shared Redis streams or shared TimescaleDB tables (`ISOLATION_VIOLATION`).
4. Upstox is seeded as `UNVERIFIED` and **disabled**, with **zero Upstox credentials or API connectivity** in M2.2.6.

---

## 4. Seeded Provider Entitlement Matrix

| Provider | Scope | Status | Classification | Team Display | Derived Team Display | Redistribution |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: |
| `UPSTOX` | `PERSONAL` | `UNVERIFIED` | `PERSONAL_RESTRICTED` | `False` | `False` | `False` |
| `BINANCE` | `TEAM` | `UNVERIFIED` | `LICENSED_RESTRICTED` | `False` | `False` | `False` |
| `FRANKFURTER` | `TEAM` | `APPROVED` | `PUBLIC` | `True` | `True` | `False` |
| `FRED` | `TEAM` | `UNVERIFIED` | `LICENSED_RESTRICTED` | `False` | `False` | `False` |
| `SEC_EDGAR` | `TEAM` | `APPROVED` | `PUBLIC` | `True` | `True` | `False` |
| `TWELVE_DATA` | `TEAM` | `UNVERIFIED` | `LICENSED_RESTRICTED` | `False` | `False` | `False` |
| `ALPACA` | `TEAM` | `UNVERIFIED` | `LICENSED_RESTRICTED` | `False` | `False` | `False` |

Providers without formal legal/redistribution verification are intentionally seeded as `UNVERIFIED` rather than fabricating commercial approval.

### Rationale for `FRANKFURTER` and `SEC_EDGAR` (`APPROVED` / `PUBLIC`)
- **`FRANKFURTER`:** Serves official public daily FX reference rates published by the ECB and central banks (`https://frankfurter.dev/`). `PUBLIC` classification and `APPROVED` status cover **internal IFI team analytics, storage, and team display**, while `allowed_redistribution=False` and `allowed_commercial_use=False` explicitly separate public availability of reference rates from external redistribution or commercial resale.
- **`SEC_EDGAR`:** Serves public US regulatory filings and XBRL disclosures (`https://www.sec.gov/os/accessing-edgar-data`, works of the US federal government / statutory public disclosures). `PUBLIC` classification and `APPROVED` status cover **internal IFI team analytics, storage, and team display**, while `allowed_redistribution=False` and `allowed_commercial_use=False` separate public regulatory access from external redistribution or commercial productization.

---

## 5. Mandatory Fail-Closed Enforcement Boundaries

All shared-pipeline entry points call `enforce_shared_pipeline_access()` or `enforce_derived_output_access()` (`backend/app/entitlements/policy.py`), which **always** fail closed (`DataAccessDeniedError` HTTP 403) when `policy_service` is `None`, missing, `UNVERIFIED`, `PENDING`, `EXPIRED`, `REVOKED`, `REJECTED`, or out of scope:
- **Ingestion Services:** `BinanceIngestionService` (`sync_historical_candles`, `sync_trades`), `TwelveDataIngestionService` (`sync_historical_bars`), `AlpacaIngestionService` (`sync_historical_bars`, `sync_latest_quotes`), `FxIngestionService` (`refresh_currencies`, `sync_historical_rates`), `MacroIngestionService` (`sync_series`), `SecIngestionService` (`sync_companies_from_tickers`, `sync_filings`, `sync_ownership_for_cik`).
- **Redis Stream Publishers:** `BinanceEventPublisher`, `FxEventPublisher`, `MacroEventPublisher`, `SecEventPublisher` (including `derived_sources` lineage checks on published payloads).
- **API Routes:** All sync endpoints pass `request.app.state.data_access_policy_service`; team data-display routes enforce `DataPurpose.DASHBOARD_DISPLAY` at `DataAccessScope.TEAM`.

---

## 6. Derived Analytics & Lineage Inheritance

`DataAccessPolicyService.validate_derived_output()` enforces strict lineage inheritance:
- Missing source lineage (`source_providers=[]`) -> **DENIED** (`MISSING_LINEAGE`).
- Multi-provider outputs evaluate **every** contributing source provider.
- If **any** contributing provider is not `APPROVED`, exceeds scope, or has `allowed_derived_team_display=False`, shared team display is **DENIED** (`DERIVED_DISPLAY_NOT_PERMITTED`).

---

## 6. Security & API Limitations

- No secrets, API keys, or confidential authorization document paths (`authorization_document_reference`) are exposed in `ProviderEntitlementPublicResponse` or Redis events.
- Because IFI does not yet have an administrative authentication/RBAC layer, **no publicly accessible mutation endpoints** (`POST`/`PATCH`/`DELETE`) are exposed under `/api/v1/entitlements`. All entitlement mutations occur through audited internal Python APIs (`ProviderEntitlementRegistry.register`, `update_status`, `revoke`).
