"""Read-only API routes for inspecting provider entitlements and access permissions."""

from fastapi import APIRouter, Query, Request

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.entitlements.policy import DataAccessPolicyService
from app.entitlements.registry import (
    ProviderEntitlementRegistry,
    seed_default_entitlements,
)
from app.entitlements.schemas import (
    EntitlementListResponse,
    EntitlementPermissionsResponse,
    EntitlementStatusResponse,
    ProviderEntitlementPublicResponse,
)

router = APIRouter(prefix="/entitlements", tags=["Entitlements"])


def _get_policy_service(request: Request) -> DataAccessPolicyService:
    service = getattr(request.app.state, "data_access_policy_service", None)
    if service is None:
        registry = seed_default_entitlements(ProviderEntitlementRegistry())
        service = DataAccessPolicyService(registry)
        request.app.state.entitlement_registry = registry
        request.app.state.data_access_policy_service = service
    return service


@router.get("", response_model=EntitlementListResponse)
async def list_entitlements(request: Request) -> EntitlementListResponse:
    """List all registered provider entitlements (sanitized, read-only)."""
    service = _get_policy_service(request)
    records = service.registry.list_all()
    items = [ProviderEntitlementPublicResponse.from_record(r) for r in records]
    return EntitlementListResponse(items=items, total=len(items))


@router.get("/{provider_code}", response_model=ProviderEntitlementPublicResponse)
async def get_entitlement(provider_code: str, request: Request) -> ProviderEntitlementPublicResponse:
    """Retrieve a single provider's entitlement record (sanitized, read-only)."""
    service = _get_policy_service(request)
    record = service.registry.get(provider_code)
    if record is None:
        raise IFIException(
            f"Entitlement not found for provider '{provider_code}'.",
            status_code=404,
            error_code="entitlement_not_found",
            details={"provider_code": provider_code},
        )
    return ProviderEntitlementPublicResponse.from_record(record)


@router.get("/{provider_code}/status", response_model=EntitlementStatusResponse)
async def get_entitlement_status(provider_code: str, request: Request) -> EntitlementStatusResponse:
    """Retrieve a provider's current authorization and effective access status."""
    service = _get_policy_service(request)
    return service.get_provider_access_status(provider_code)


@router.get("/{provider_code}/permissions", response_model=EntitlementPermissionsResponse)
async def get_entitlement_permissions(
    provider_code: str,
    request: Request,
    scope: DataAccessScope = Query(default=DataAccessScope.TEAM),
) -> EntitlementPermissionsResponse:
    """Evaluate all DataPurpose permissions for a provider at the requested scope."""
    service = _get_policy_service(request)
    return service.get_provider_permissions(provider_code, requested_scope=scope)
