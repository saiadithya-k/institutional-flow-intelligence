"""Centralized registry for provider entitlements and entitlement audit history."""

from datetime import datetime, timezone

from app.core.exceptions import IFIException
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
)
from app.entitlements.schemas import EntitlementAuditEntry, ProviderEntitlementRecord

_PROVIDER_ALIASES: dict[str, str] = {
    "BINANCE_SPOT": "BINANCE",
    "BINANCE_SPOT_PROVIDER": "BINANCE",
    "BINANCE": "BINANCE",
    "FRANKFURTER": "FRANKFURTER",
    "FRED": "FRED",
    "SEC_EDGAR": "SEC_EDGAR",
    "TWELVE_DATA": "TWELVE_DATA",
    "ALPACA": "ALPACA",
    "UPSTOX": "UPSTOX",
    "NSE_BSE_PUBLIC": "NSE_BSE_PUBLIC",
}


def normalize_provider_code(provider_code: str) -> str:
    """Normalize provider code aliases to canonical entitlement keys."""
    cleaned = provider_code.strip().upper()
    return _PROVIDER_ALIASES.get(cleaned, cleaned)


class DuplicateEntitlementError(IFIException):
    """Raised when registering an entitlement for an already-registered provider."""

    def __init__(self, provider_code: str) -> None:
        super().__init__(
            message=f"Entitlement already registered for provider '{provider_code}'.",
            status_code=409,
            error_code="duplicate_entitlement",
            details={"provider_code": provider_code},
        )


class ProviderEntitlementRegistry:
    """In-memory authoritative registry for provider entitlements and audit logs."""

    def __init__(self) -> None:
        self._entitlements: dict[str, ProviderEntitlementRecord] = {}
        self._audit_log: list[EntitlementAuditEntry] = []

    def register(
        self,
        record: ProviderEntitlementRecord,
        *,
        actor: str = "system",
        reason: str = "Registered provider entitlement.",
        replace: bool = False,
    ) -> ProviderEntitlementRecord:
        """Register a provider entitlement record and append an audit entry."""
        code = normalize_provider_code(record.provider_code)
        normalized_record = record.model_copy(update={"provider_code": code})
        if code in self._entitlements and not replace:
            raise DuplicateEntitlementError(code)
        previous = self._entitlements.get(code)
        self._entitlements[code] = normalized_record
        self._audit_log.append(
            EntitlementAuditEntry(
                entitlement_id=normalized_record.id,
                provider_code=code,
                action="UPDATED" if previous else "REGISTERED",
                previous_status=previous.authorization_status if previous else None,
                new_status=normalized_record.authorization_status,
                actor=actor,
                reason=reason,
            )
        )
        return normalized_record

    def get(self, provider_code: str) -> ProviderEntitlementRecord | None:
        """Retrieve an entitlement record by provider code or alias."""
        return self._entitlements.get(normalize_provider_code(provider_code))

    def list_all(self) -> list[ProviderEntitlementRecord]:
        """Return all registered entitlements sorted by provider_code."""
        return [self._entitlements[k] for k in sorted(self._entitlements.keys())]

    def update_status(
        self,
        provider_code: str,
        new_status: AuthorizationStatus,
        *,
        actor: str = "system",
        reason: str = "Status updated.",
    ) -> ProviderEntitlementRecord | None:
        """Update authorization status for a registered provider and record audit entry."""
        code = normalize_provider_code(provider_code)
        existing = self._entitlements.get(code)
        if existing is None:
            return None
        now = datetime.now(timezone.utc)
        updated = existing.model_copy(
            update={
                "authorization_status": new_status,
                "reviewed_at": now,
                "reviewed_by": actor,
                "updated_at": now,
            }
        )
        self._entitlements[code] = updated
        self._audit_log.append(
            EntitlementAuditEntry(
                entitlement_id=updated.id,
                provider_code=code,
                action=f"STATUS_{new_status.value}",
                previous_status=existing.authorization_status,
                new_status=new_status,
                actor=actor,
                reason=reason,
            )
        )
        return updated

    def revoke(
        self,
        provider_code: str,
        *,
        actor: str = "system",
        reason: str = "Entitlement revoked.",
    ) -> ProviderEntitlementRecord | None:
        """Revoke a provider entitlement immediately."""
        return self.update_status(
            provider_code,
            AuthorizationStatus.REVOKED,
            actor=actor,
            reason=reason,
        )

    def is_expired(
        self,
        record: ProviderEntitlementRecord,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Return True if the entitlement has passed valid_until or is not yet valid_from."""
        current = now or datetime.now(timezone.utc)
        if record.valid_until is not None and current >= record.valid_until:
            return True
        if record.valid_from is not None and current < record.valid_from:
            return True
        return False

    def audit_history(self, provider_code: str | None = None) -> list[EntitlementAuditEntry]:
        """Return audit log entries, optionally filtered by provider_code."""
        if provider_code is None:
            return list(self._audit_log)
        code = normalize_provider_code(provider_code)
        return [entry for entry in self._audit_log if entry.provider_code == code]


def build_default_entitlements() -> list[ProviderEntitlementRecord]:
    """Construct policy-derived seed entitlements for all known and future providers."""
    return [
        ProviderEntitlementRecord(
            provider_code="UPSTOX",
            entitlement_name="Upstox Individual API (Personal Research)",
            access_scope=DataAccessScope.PERSONAL,
            authorization_status=AuthorizationStatus.PENDING,
            data_classification=DataClassification.PERSONAL_RESTRICTED,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=False,
            allowed_redistribution=False,
            allowed_derived_team_display=False,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://upstox.com/developer/api-documentation/api-usage-policy/",
            notes=(
                "Policy reviewed 2026-12-12. Status is PENDING until owner completes local "
                "Analytics Token verification. Private single-account research use only; "
                "team display, shared pipelines, shared Redis streams, and redistribution are prohibited."
            ),
        ),
        ProviderEntitlementRecord(
            provider_code="BINANCE",
            entitlement_name="Binance Spot Public Market Data",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.UNVERIFIED,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=False,
            allowed_redistribution=False,
            allowed_derived_team_display=False,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://www.binance.com/en/terms",
            notes="Seeded as UNVERIFIED pending formal review of team display and redistribution rights.",
        ),
        ProviderEntitlementRecord(
            provider_code="FRANKFURTER",
            entitlement_name="Frankfurter FX Daily Reference Rates",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.APPROVED,
            data_classification=DataClassification.PUBLIC,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=True,
            allowed_redistribution=False,
            allowed_derived_team_display=True,
            allowed_export=True,
            allowed_commercial_use=False,
            authorization_reference="https://frankfurter.dev/",
            reviewed_by="system_seed",
            reviewed_at=datetime.now(timezone.utc),
            notes="Official public daily FX reference rates (not executable FX quotes).",
        ),
        ProviderEntitlementRecord(
            provider_code="FRED",
            entitlement_name="FRED Macroeconomic Series",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.UNVERIFIED,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=False,
            allowed_redistribution=False,
            allowed_derived_team_display=False,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://fred.stlouisfed.org/legal/",
            notes="Seeded as UNVERIFIED pending API credentials and series copyright review.",
        ),
        ProviderEntitlementRecord(
            provider_code="SEC_EDGAR",
            entitlement_name="SEC EDGAR Public Filings & XBRL Disclosures",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.APPROVED,
            data_classification=DataClassification.PUBLIC,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=True,
            allowed_redistribution=False,
            allowed_derived_team_display=True,
            allowed_export=True,
            allowed_commercial_use=False,
            authorization_reference="https://www.sec.gov/os/accessing-edgar-data",
            reviewed_by="system_seed",
            reviewed_at=datetime.now(timezone.utc),
            notes="Public US SEC filings and institutional ownership disclosures.",
        ),
        ProviderEntitlementRecord(
            provider_code="TWELVE_DATA",
            entitlement_name="Twelve Data Market Data API",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.UNVERIFIED,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=False,
            allowed_redistribution=False,
            allowed_derived_team_display=False,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://twelvedata.com/terms",
            notes="Seeded as UNVERIFIED; Basic plan terms do not grant team display or redistribution.",
        ),
        ProviderEntitlementRecord(
            provider_code="ALPACA",
            entitlement_name="Alpaca Market Data (IEX Basic)",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.UNVERIFIED,
            data_classification=DataClassification.LICENSED_RESTRICTED,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=False,
            allowed_redistribution=False,
            allowed_derived_team_display=False,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://alpaca.markets/terms-and-conditions",
            notes="Seeded as UNVERIFIED; Basic IEX plan terms must be verified prior to team display.",
        ),
        ProviderEntitlementRecord(
            provider_code="NSE_BSE_PUBLIC",
            entitlement_name="NSE/BSE Official Public Corporate Disclosures",
            access_scope=DataAccessScope.TEAM,
            authorization_status=AuthorizationStatus.APPROVED,
            data_classification=DataClassification.PUBLIC,
            allowed_storage=True,
            allowed_retention=True,
            allowed_internal_analytics=True,
            allowed_ml_training=True,
            allowed_backtesting=True,
            allowed_paper_trading=True,
            allowed_team_display=True,
            allowed_redistribution=False,
            allowed_derived_team_display=True,
            allowed_export=False,
            allowed_commercial_use=False,
            authorization_reference="https://www.nseindia.com/ & https://www.bseindia.com/",
            reviewed_by="system_seed",
            reviewed_at=datetime.now(timezone.utc),
            notes="Zero-cost official exchange corporate announcements, filings, and shareholding disclosures.",
        ),
    ]


def seed_default_entitlements(registry: ProviderEntitlementRegistry) -> ProviderEntitlementRegistry:
    """Populate a registry with all default policy-derived seed entitlements."""
    for record in build_default_entitlements():
        if registry.get(record.provider_code) is None:
            registry.register(record, actor="system_seed", reason="Initial M2.2.6 policy seed.")
    return registry
