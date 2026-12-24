"""Domain enums for the Provider Entitlement & Data Access-Control Framework."""

from enum import Enum


class DataAccessScope(str, Enum):
    """Approved or requested audience scope for provider data."""

    PERSONAL = "PERSONAL"
    TEAM = "TEAM"
    ORGANIZATION = "ORGANIZATION"
    PUBLIC = "PUBLIC"

    @property
    def rank(self) -> int:
        """Numeric hierarchy where wider scopes have higher rank."""
        return _SCOPE_RANK[self]

    def allows(self, requested: "DataAccessScope") -> bool:
        """Return True if this approved scope covers the requested scope."""
        return self.rank >= requested.rank


_SCOPE_RANK: dict[DataAccessScope, int] = {
    DataAccessScope.PERSONAL: 1,
    DataAccessScope.TEAM: 2,
    DataAccessScope.ORGANIZATION: 3,
    DataAccessScope.PUBLIC: 4,
}


class AuthorizationStatus(str, Enum):
    """Lifecycle status of a provider entitlement record."""

    UNVERIFIED = "UNVERIFIED"
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    REJECTED = "REJECTED"


class DataClassification(str, Enum):
    """Sensitivity and redistribution classification of provider or derived data."""

    PUBLIC = "PUBLIC"
    LICENSED_RESTRICTED = "LICENSED_RESTRICTED"
    PERSONAL_RESTRICTED = "PERSONAL_RESTRICTED"
    CONFIDENTIAL = "CONFIDENTIAL"
    DERIVED_RESTRICTED = "DERIVED_RESTRICTED"


class DataPurpose(str, Enum):
    """Intended downstream use for provider or derived data."""

    INGESTION = "INGESTION"
    STORAGE = "STORAGE"
    ANALYTICS = "ANALYTICS"
    ML_TRAINING = "ML_TRAINING"
    BACKTESTING = "BACKTESTING"
    PAPER_TRADING = "PAPER_TRADING"
    DASHBOARD_DISPLAY = "DASHBOARD_DISPLAY"
    EXPORT = "EXPORT"
    REDISTRIBUTION = "REDISTRIBUTION"
    COMMERCIAL_USE = "COMMERCIAL_USE"


class EntitlementReasonCode(str, Enum):
    """Structured decision codes for access-control evaluation."""

    ALLOWED = "ALLOWED"
    ENTITLEMENT_NOT_FOUND = "ENTITLEMENT_NOT_FOUND"
    AUTHORIZATION_UNVERIFIED = "AUTHORIZATION_UNVERIFIED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_REVOKED = "AUTHORIZATION_REVOKED"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    SCOPE_EXCEEDED = "SCOPE_EXCEEDED"
    PURPOSE_NOT_PERMITTED = "PURPOSE_NOT_PERMITTED"
    DERIVED_DISPLAY_NOT_PERMITTED = "DERIVED_DISPLAY_NOT_PERMITTED"
    CLASSIFICATION_RESTRICTED = "CLASSIFICATION_RESTRICTED"
    MISSING_LINEAGE = "MISSING_LINEAGE"
    MISSING_AUTHORIZATION_METADATA = "MISSING_AUTHORIZATION_METADATA"
    ISOLATION_VIOLATION = "ISOLATION_VIOLATION"
