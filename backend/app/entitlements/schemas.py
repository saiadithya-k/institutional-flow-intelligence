"""Pydantic schemas for provider entitlements, data access contexts, and policy decisions."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
    DataPurpose,
    EntitlementReasonCode,
)


class ProviderEntitlementRecord(BaseModel):
    """In-memory and domain representation of a provider entitlement."""

    id: UUID = Field(default_factory=uuid4)
    provider_code: str = Field(min_length=1, max_length=64)
    entitlement_name: str = Field(min_length=1, max_length=255)
    access_scope: DataAccessScope
    authorization_status: AuthorizationStatus = AuthorizationStatus.UNVERIFIED
    data_classification: DataClassification

    allowed_storage: bool = False
    allowed_retention: bool = False
    allowed_internal_analytics: bool = False
    allowed_ml_training: bool = False
    allowed_backtesting: bool = False
    allowed_paper_trading: bool = False
    allowed_team_display: bool = False
    allowed_redistribution: bool = False
    allowed_derived_team_display: bool = False
    allowed_export: bool = False
    allowed_commercial_use: bool = False

    valid_from: datetime | None = None
    valid_until: datetime | None = None
    authorization_reference: str | None = None
    authorization_document_reference: str | None = None
    notes: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DataAccessContext(BaseModel):
    """Provenance and entitlement context carried across IFI data pipelines."""

    provider_code: str
    entitlement_id: UUID
    data_classification: DataClassification
    permitted_scope: DataAccessScope
    source_timestamp: datetime | None = None
    received_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    authorization_version: str = "1.0"


class AccessDecision(BaseModel):
    """Structured result of a DataAccessPolicyService evaluation."""

    allowed: bool
    provider_code: str
    requested_purpose: DataPurpose
    requested_scope: DataAccessScope
    reason_code: EntitlementReasonCode
    human_readable_reason: str
    entitlement_reference: str | None = None
    data_classification: DataClassification | None = None


class DerivedOutputLineage(BaseModel):
    """Lineage metadata for derived analytics, rankings, ML features, and signals."""

    source_providers: list[str] = Field(default_factory=list)
    output_name: str | None = None
    is_derived: bool = True


class EntitlementAuditEntry(BaseModel):
    """Audit trail entry for entitlement lifecycle changes."""

    id: UUID = Field(default_factory=uuid4)
    entitlement_id: UUID | None = None
    provider_code: str
    action: str
    previous_status: AuthorizationStatus | None = None
    new_status: AuthorizationStatus | None = None
    actor: str = "system"
    reason: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProviderEntitlementPublicResponse(BaseModel):
    """Sanitized public API view of a provider entitlement (excludes confidential doc refs)."""

    id: UUID
    provider_code: str
    entitlement_name: str
    access_scope: DataAccessScope
    authorization_status: AuthorizationStatus
    data_classification: DataClassification
    allowed_storage: bool
    allowed_retention: bool
    allowed_internal_analytics: bool
    allowed_ml_training: bool
    allowed_backtesting: bool
    allowed_paper_trading: bool
    allowed_team_display: bool
    allowed_redistribution: bool
    allowed_derived_team_display: bool
    allowed_export: bool
    allowed_commercial_use: bool
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    authorization_reference: str | None = None
    notes: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: ProviderEntitlementRecord) -> "ProviderEntitlementPublicResponse":
        """Build a public-safe response from an internal entitlement record."""
        return cls(
            id=record.id,
            provider_code=record.provider_code,
            entitlement_name=record.entitlement_name,
            access_scope=record.access_scope,
            authorization_status=record.authorization_status,
            data_classification=record.data_classification,
            allowed_storage=record.allowed_storage,
            allowed_retention=record.allowed_retention,
            allowed_internal_analytics=record.allowed_internal_analytics,
            allowed_ml_training=record.allowed_ml_training,
            allowed_backtesting=record.allowed_backtesting,
            allowed_paper_trading=record.allowed_paper_trading,
            allowed_team_display=record.allowed_team_display,
            allowed_redistribution=record.allowed_redistribution,
            allowed_derived_team_display=record.allowed_derived_team_display,
            allowed_export=record.allowed_export,
            allowed_commercial_use=record.allowed_commercial_use,
            valid_from=record.valid_from,
            valid_until=record.valid_until,
            authorization_reference=record.authorization_reference,
            notes=record.notes,
            reviewed_at=record.reviewed_at,
            reviewed_by=record.reviewed_by,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class EntitlementListResponse(BaseModel):
    """Response schema for listing registered provider entitlements."""

    items: list[ProviderEntitlementPublicResponse]
    total: int


class EntitlementStatusResponse(BaseModel):
    """Summary of a provider's current authorization and effective availability."""

    provider_code: str
    registered: bool
    authorization_status: AuthorizationStatus | None = None
    access_scope: DataAccessScope | None = None
    data_classification: DataClassification | None = None
    is_expired: bool = False
    is_effectively_authorized: bool = False
    entitlement_reference: str | None = None
    reason: str


class PurposePermissionStatus(BaseModel):
    """Decision summary for a single purpose at a requested scope."""

    purpose: DataPurpose
    requested_scope: DataAccessScope
    allowed: bool
    reason_code: EntitlementReasonCode
    reason: str


class EntitlementPermissionsResponse(BaseModel):
    """Matrix of purpose permissions for a provider at a given access scope."""

    provider_code: str
    requested_scope: DataAccessScope
    authorization_status: AuthorizationStatus | None = None
    permissions: list[PurposePermissionStatus]


class EntitlementMetrics(BaseModel):
    """Runtime counters for entitlement policy evaluations."""

    total_checks: int = 0
    allowed_count: int = 0
    denied_count: int = 0
    denied_by_reason: dict[str, int] = Field(default_factory=dict)
    denied_by_provider: dict[str, int] = Field(default_factory=dict)
