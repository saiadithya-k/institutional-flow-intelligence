"""Fail-closed DataAccessPolicyService for enforcing provider entitlements across IFI."""

from datetime import datetime, timezone
import logging

from app.core.exceptions import IFIException
from app.entitlements.enums import (
    AuthorizationStatus,
    DataAccessScope,
    DataClassification,
    DataPurpose,
    EntitlementReasonCode,
)
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    normalize_provider_code,
)
from app.entitlements.schemas import (
    AccessDecision,
    DataAccessContext,
    DerivedOutputLineage,
    EntitlementMetrics,
    EntitlementPermissionsResponse,
    EntitlementStatusResponse,
    ProviderEntitlementRecord,
    PurposePermissionStatus,
)

logger = logging.getLogger(__name__)


class DataAccessDeniedError(IFIException):
    """Raised when fail-closed entitlement enforcement rejects a data operation."""

    def __init__(self, decision: AccessDecision) -> None:
        super().__init__(
            message=decision.human_readable_reason,
            status_code=403,
            error_code="data_access_denied",
            details={
                "provider_code": decision.provider_code,
                "requested_purpose": decision.requested_purpose.value,
                "requested_scope": decision.requested_scope.value,
                "reason_code": decision.reason_code.value,
                "entitlement_reference": decision.entitlement_reference,
            },
        )
        self.decision = decision


class DataAccessPolicyService:
    """Centralized, fail-closed policy enforcement engine for provider and derived data."""

    def __init__(self, registry: ProviderEntitlementRegistry) -> None:
        self._registry = registry
        self._metrics = EntitlementMetrics()

    @property
    def registry(self) -> ProviderEntitlementRegistry:
        """Return the underlying ProviderEntitlementRegistry."""
        return self._registry

    def get_metrics(self) -> EntitlementMetrics:
        """Return a snapshot of runtime access-control evaluation metrics."""
        return self._metrics.model_copy(deep=True)

    def _record_decision(self, decision: AccessDecision) -> AccessDecision:
        self._metrics.total_checks += 1
        if decision.allowed:
            self._metrics.allowed_count += 1
        else:
            self._metrics.denied_count += 1
            reason_key = decision.reason_code.value
            self._metrics.denied_by_reason[reason_key] = (
                self._metrics.denied_by_reason.get(reason_key, 0) + 1
            )
            self._metrics.denied_by_provider[decision.provider_code] = (
                self._metrics.denied_by_provider.get(decision.provider_code, 0) + 1
            )
            logger.warning(
                "Data access denied for provider=%s purpose=%s scope=%s reason=%s",
                decision.provider_code,
                decision.requested_purpose.value,
                decision.requested_scope.value,
                decision.reason_code.value,
            )
        return decision

    def _purpose_permitted(
        self,
        record: ProviderEntitlementRecord,
        purpose: DataPurpose,
        requested_scope: DataAccessScope,
    ) -> tuple[bool, EntitlementReasonCode, str]:
        if purpose == DataPurpose.INGESTION:
            # Ingestion requires an approved, non-expired entitlement within scope.
            return True, EntitlementReasonCode.ALLOWED, "Ingestion permitted."
        if purpose == DataPurpose.STORAGE:
            if not record.allowed_storage:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Storage is not permitted for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Storage permitted."
        if purpose == DataPurpose.ANALYTICS:
            if not record.allowed_internal_analytics:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Internal analytics is not permitted for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Internal analytics permitted."
        if purpose == DataPurpose.ML_TRAINING:
            if not record.allowed_ml_training:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "ML training is not permitted for this provider."
            return True, EntitlementReasonCode.ALLOWED, "ML training permitted."
        if purpose == DataPurpose.BACKTESTING:
            if not record.allowed_backtesting:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Backtesting is not permitted for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Backtesting permitted."
        if purpose == DataPurpose.PAPER_TRADING:
            if not record.allowed_paper_trading:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Paper trading is not permitted for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Paper trading permitted."
        if purpose == DataPurpose.DASHBOARD_DISPLAY:
            if requested_scope == DataAccessScope.PERSONAL:
                if not record.allowed_internal_analytics:
                    return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Personal display/analytics is not permitted."
                return True, EntitlementReasonCode.ALLOWED, "Personal display permitted."
            if not record.allowed_team_display:
                return (
                    False,
                    EntitlementReasonCode.PURPOSE_NOT_PERMITTED,
                    "Team/shared dashboard display is prohibited for this provider.",
                )
            return True, EntitlementReasonCode.ALLOWED, "Team dashboard display permitted."
        if purpose == DataPurpose.EXPORT:
            if not record.allowed_export:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Data export is prohibited for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Data export permitted."
        if purpose == DataPurpose.REDISTRIBUTION:
            if not record.allowed_redistribution:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Redistribution is prohibited for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Redistribution permitted."
        if purpose == DataPurpose.COMMERCIAL_USE:
            if not record.allowed_commercial_use:
                return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Commercial use is prohibited for this provider."
            return True, EntitlementReasonCode.ALLOWED, "Commercial use permitted."
        return False, EntitlementReasonCode.PURPOSE_NOT_PERMITTED, "Unknown purpose denied fail-closed."

    def check_access(
        self,
        provider_code: str,
        purpose: DataPurpose,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        data_classification: DataClassification | None = None,
        *,
        now: datetime | None = None,
        record_metrics: bool = True,
    ) -> AccessDecision:
        """Evaluate whether a provider may be used for a given purpose and scope (fail-closed)."""
        code = normalize_provider_code(provider_code)
        record = self._registry.get(code)

        def _finish(decision: AccessDecision) -> AccessDecision:
            return self._record_decision(decision) if record_metrics else decision

        if record is None:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.ENTITLEMENT_NOT_FOUND,
                    human_readable_reason=f"No entitlement record found for provider '{code}'. Access denied fail-closed.",
                )
            )

        status = record.authorization_status
        if status == AuthorizationStatus.UNVERIFIED:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.AUTHORIZATION_UNVERIFIED,
                    human_readable_reason=f"Provider '{code}' entitlement is UNVERIFIED.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )
        if status == AuthorizationStatus.PENDING:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.AUTHORIZATION_PENDING,
                    human_readable_reason=f"Provider '{code}' entitlement is PENDING approval.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )
        if status == AuthorizationStatus.REVOKED:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.AUTHORIZATION_REVOKED,
                    human_readable_reason=f"Provider '{code}' entitlement has been REVOKED.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )
        if status == AuthorizationStatus.REJECTED:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.AUTHORIZATION_REJECTED,
                    human_readable_reason=f"Provider '{code}' entitlement was REJECTED.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )
        if status == AuthorizationStatus.EXPIRED or self._registry.is_expired(record, now=now):
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.AUTHORIZATION_EXPIRED,
                    human_readable_reason=f"Provider '{code}' entitlement has EXPIRED.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )
        if status != AuthorizationStatus.APPROVED:
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.MISSING_AUTHORIZATION_METADATA,
                    human_readable_reason=f"Provider '{code}' has unrecognized authorization status.",
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )

        if not record.access_scope.allows(requested_scope):
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.SCOPE_EXCEEDED,
                    human_readable_reason=(
                        f"Requested scope '{requested_scope.value}' exceeds approved scope "
                        f"'{record.access_scope.value}' for provider '{code}'."
                    ),
                    entitlement_reference=record.authorization_reference,
                    data_classification=record.data_classification,
                )
            )

        effective_classification = data_classification or record.data_classification
        if (
            effective_classification == DataClassification.PERSONAL_RESTRICTED
            and requested_scope != DataAccessScope.PERSONAL
        ):
            return _finish(
                AccessDecision(
                    allowed=False,
                    provider_code=code,
                    requested_purpose=purpose,
                    requested_scope=requested_scope,
                    reason_code=EntitlementReasonCode.ISOLATION_VIOLATION,
                    human_readable_reason=(
                        f"PERSONAL_RESTRICTED data from '{code}' cannot enter '{requested_scope.value}' pipelines."
                    ),
                    entitlement_reference=record.authorization_reference,
                    data_classification=effective_classification,
                )
            )

        permitted, reason_code, reason_text = self._purpose_permitted(record, purpose, requested_scope)
        return _finish(
            AccessDecision(
                allowed=permitted,
                provider_code=code,
                requested_purpose=purpose,
                requested_scope=requested_scope,
                reason_code=reason_code,
                human_readable_reason=reason_text,
                entitlement_reference=record.authorization_reference,
                data_classification=effective_classification,
            )
        )

    def require_access(
        self,
        provider_code: str,
        purpose: DataPurpose,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        data_classification: DataClassification | None = None,
        *,
        now: datetime | None = None,
    ) -> AccessDecision:
        """Enforce access and raise DataAccessDeniedError if denied."""
        decision = self.check_access(
            provider_code,
            purpose,
            requested_scope,
            data_classification,
            now=now,
        )
        if not decision.allowed:
            raise DataAccessDeniedError(decision)
        return decision

    def build_data_context(
        self,
        provider_code: str,
        source_timestamp: datetime | None = None,
    ) -> DataAccessContext:
        """Build a DataAccessContext after verifying INGESTION access at the provider's scope."""
        code = normalize_provider_code(provider_code)
        record = self._registry.get(code)
        if record is None:
            decision = self.check_access(code, DataPurpose.INGESTION, DataAccessScope.TEAM)
            raise DataAccessDeniedError(decision)
        self.require_access(code, DataPurpose.INGESTION, record.access_scope)
        return DataAccessContext(
            provider_code=code,
            entitlement_id=record.id,
            data_classification=record.data_classification,
            permitted_scope=record.access_scope,
            source_timestamp=source_timestamp,
            received_timestamp=datetime.now(timezone.utc),
        )

    def validate_data_flow(
        self,
        provider_code: str,
        *,
        purposes: list[DataPurpose],
        target_scope: DataAccessScope = DataAccessScope.TEAM,
        target_is_shared_pipeline: bool = True,
    ) -> AccessDecision:
        """Validate a multi-stage data flow (e.g. ingestion + storage + Redis + team display)."""
        code = normalize_provider_code(provider_code)
        record = self._registry.get(code)
        if (
            target_is_shared_pipeline
            and record is not None
            and record.data_classification == DataClassification.PERSONAL_RESTRICTED
        ):
            decision = AccessDecision(
                allowed=False,
                provider_code=code,
                requested_purpose=purposes[0] if purposes else DataPurpose.INGESTION,
                requested_scope=target_scope,
                reason_code=EntitlementReasonCode.ISOLATION_VIOLATION,
                human_readable_reason=(
                    f"Provider '{code}' is PERSONAL_RESTRICTED and cannot enter shared team pipelines, "
                    "shared Redis streams, or shared TimescaleDB tables."
                ),
                entitlement_reference=record.authorization_reference,
                data_classification=record.data_classification,
            )
            return self._record_decision(decision)

        last_decision: AccessDecision | None = None
        for purpose in purposes:
            decision = self.check_access(code, purpose, target_scope)
            if not decision.allowed:
                return decision
            last_decision = decision

        if last_decision is None:
            return self.check_access(code, DataPurpose.INGESTION, target_scope)
        return last_decision

    def validate_derived_output(
        self,
        lineage: DerivedOutputLineage,
        *,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
        purpose: DataPurpose = DataPurpose.DASHBOARD_DISPLAY,
    ) -> AccessDecision:
        """Evaluate derived analytics/ranking/ML output against all contributing source providers."""
        if not lineage.source_providers:
            decision = AccessDecision(
                allowed=False,
                provider_code="UNKNOWN",
                requested_purpose=purpose,
                requested_scope=requested_scope,
                reason_code=EntitlementReasonCode.MISSING_LINEAGE,
                human_readable_reason="Derived output is missing source provider lineage; denied fail-closed.",
                data_classification=DataClassification.DERIVED_RESTRICTED,
            )
            return self._record_decision(decision)

        for raw_provider in lineage.source_providers:
            code = normalize_provider_code(raw_provider)
            record = self._registry.get(code)
            base_decision = self.check_access(code, DataPurpose.ANALYTICS, requested_scope)
            if not base_decision.allowed:
                return base_decision
            if record is not None and purpose == DataPurpose.DASHBOARD_DISPLAY and requested_scope != DataAccessScope.PERSONAL:
                if not record.allowed_derived_team_display:
                    decision = AccessDecision(
                        allowed=False,
                        provider_code=code,
                        requested_purpose=purpose,
                        requested_scope=requested_scope,
                        reason_code=EntitlementReasonCode.DERIVED_DISPLAY_NOT_PERMITTED,
                        human_readable_reason=(
                            f"Derived output '{lineage.output_name or 'unnamed'}' includes source '{code}' "
                            "which prohibits derived team display."
                        ),
                        entitlement_reference=record.authorization_reference,
                        data_classification=DataClassification.DERIVED_RESTRICTED,
                    )
                    return self._record_decision(decision)
            elif purpose not in (DataPurpose.ANALYTICS, DataPurpose.DASHBOARD_DISPLAY):
                purpose_decision = self.check_access(code, purpose, requested_scope)
                if not purpose_decision.allowed:
                    return purpose_decision

        return self._record_decision(
            AccessDecision(
                allowed=True,
                provider_code=",".join(normalize_provider_code(p) for p in lineage.source_providers),
                requested_purpose=purpose,
                requested_scope=requested_scope,
                reason_code=EntitlementReasonCode.ALLOWED,
                human_readable_reason="Derived output permitted across all contributing source providers.",
                data_classification=DataClassification.DERIVED_RESTRICTED,
            )
        )

    def get_provider_access_status(self, provider_code: str) -> EntitlementStatusResponse:
        """Return a structured authorization status summary for a provider."""
        code = normalize_provider_code(provider_code)
        record = self._registry.get(code)
        if record is None:
            return EntitlementStatusResponse(
                provider_code=code,
                registered=False,
                is_effectively_authorized=False,
                reason=f"No entitlement record registered for '{code}'.",
            )
        expired = self._registry.is_expired(record)
        decision = self.check_access(
            code,
            DataPurpose.INGESTION,
            record.access_scope,
            record_metrics=False,
        )
        return EntitlementStatusResponse(
            provider_code=code,
            registered=True,
            authorization_status=record.authorization_status,
            access_scope=record.access_scope,
            data_classification=record.data_classification,
            is_expired=expired,
            is_effectively_authorized=decision.allowed,
            entitlement_reference=record.authorization_reference,
            reason=decision.human_readable_reason,
        )

    def get_provider_permissions(
        self,
        provider_code: str,
        requested_scope: DataAccessScope = DataAccessScope.TEAM,
    ) -> EntitlementPermissionsResponse:
        """Return the full purpose-permission matrix for a provider at a requested scope."""
        code = normalize_provider_code(provider_code)
        record = self._registry.get(code)
        permissions = []
        for purpose in DataPurpose:
            decision = self.check_access(
                code,
                purpose,
                requested_scope,
                record_metrics=False,
            )
            permissions.append(
                PurposePermissionStatus(
                    purpose=purpose,
                    requested_scope=requested_scope,
                    allowed=decision.allowed,
                    reason_code=decision.reason_code,
                    reason=decision.human_readable_reason,
                )
            )
        return EntitlementPermissionsResponse(
            provider_code=code,
            requested_scope=requested_scope,
            authorization_status=record.authorization_status if record else None,
            permissions=permissions,
        )


def enforce_shared_pipeline_access(
    policy_service: DataAccessPolicyService | None,
    provider_code: str,
    *,
    purposes: list[DataPurpose],
    target_scope: DataAccessScope = DataAccessScope.TEAM,
    target_is_shared_pipeline: bool = True,
) -> AccessDecision:
    """Fail-closed shared-pipeline gate: missing policy_service is always denied."""
    code = normalize_provider_code(provider_code)
    if policy_service is None:
        decision = AccessDecision(
            allowed=False,
            provider_code=code,
            requested_purpose=purposes[0] if purposes else DataPurpose.INGESTION,
            requested_scope=target_scope,
            reason_code=EntitlementReasonCode.MISSING_AUTHORIZATION_METADATA,
            human_readable_reason=(
                f"DataAccessPolicyService is missing for shared-pipeline access to '{code}'. "
                "Denied fail-closed."
            ),
        )
        raise DataAccessDeniedError(decision)
    decision = policy_service.validate_data_flow(
        code,
        purposes=purposes,
        target_scope=target_scope,
        target_is_shared_pipeline=target_is_shared_pipeline,
    )
    if not decision.allowed:
        raise DataAccessDeniedError(decision)
    return decision


def enforce_derived_output_access(
    policy_service: DataAccessPolicyService | None,
    lineage: DerivedOutputLineage,
    *,
    requested_scope: DataAccessScope = DataAccessScope.TEAM,
    purpose: DataPurpose = DataPurpose.DASHBOARD_DISPLAY,
) -> AccessDecision:
    """Fail-closed derived-output gate: missing policy_service or lineage is always denied."""
    if policy_service is None:
        decision = AccessDecision(
            allowed=False,
            provider_code=",".join(normalize_provider_code(p) for p in lineage.source_providers) or "UNKNOWN",
            requested_purpose=purpose,
            requested_scope=requested_scope,
            reason_code=EntitlementReasonCode.MISSING_AUTHORIZATION_METADATA,
            human_readable_reason=(
                "DataAccessPolicyService is missing for derived output validation. Denied fail-closed."
            ),
            data_classification=DataClassification.DERIVED_RESTRICTED,
        )
        raise DataAccessDeniedError(decision)
    decision = policy_service.validate_derived_output(
        lineage,
        requested_scope=requested_scope,
        purpose=purpose,
    )
    if not decision.allowed:
        raise DataAccessDeniedError(decision)
    return decision
