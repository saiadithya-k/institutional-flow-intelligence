"""Provider Entitlement & Data Access-Control Framework package."""

from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
    DataPurpose,
    EntitlementReasonCode,
)
from app.entitlements.models import EntitlementAuditLog, ProviderEntitlement
from app.entitlements.policy import (
    DataAccessDeniedError,
    DataAccessPolicyService,
    enforce_derived_output_access,
    enforce_shared_pipeline_access,
)
from app.entitlements.registry import (
    DuplicateEntitlementError,
    ProviderEntitlementRegistry,
    build_default_entitlements,
    normalize_provider_code,
    seed_default_entitlements,
)
from app.entitlements.schemas import (
    AccessDecision,
    DataAccessContext,
    DerivedOutputLineage,
    EntitlementAuditEntry,
    EntitlementListResponse,
    EntitlementMetrics,
    EntitlementPermissionsResponse,
    EntitlementStatusResponse,
    ProviderEntitlementPublicResponse,
    ProviderEntitlementRecord,
)

__all__ = [
    "AccessDecision",
    "AuthorizationStatus",
    "DataAccessContext",
    "DataAccessDeniedError",
    "DataAccessPolicyService",
    "enforce_derived_output_access",
    "enforce_shared_pipeline_access",
    "DataAccessScope",
    "DataClassification",
    "DataPurpose",
    "DerivedOutputLineage",
    "DuplicateEntitlementError",
    "EntitlementAuditEntry",
    "EntitlementAuditLog",
    "EntitlementListResponse",
    "EntitlementMetrics",
    "EntitlementPermissionsResponse",
    "EntitlementReasonCode",
    "EntitlementStatusResponse",
    "ProviderEntitlement",
    "ProviderEntitlementPublicResponse",
    "ProviderEntitlementRecord",
    "ProviderEntitlementRegistry",
    "build_default_entitlements",
    "normalize_provider_code",
    "seed_default_entitlements",
]
