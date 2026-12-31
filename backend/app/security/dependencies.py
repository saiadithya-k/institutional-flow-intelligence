"""FastAPI authentication and RBAC permission dependencies."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from fastapi import Depends, Header, Request

from app.core.exceptions import IFIException
from app.security.enums import PermissionCode, SecurityAuditEventType, UserStatus
from app.security.schemas import AuthenticatedPrincipal
from app.security.service import SecurityService

_LOCAL_OWNER_UUID = UUID("00000000-0000-0000-0000-000000000002")


def get_security_service(request: Request) -> SecurityService:
    svc = getattr(request.app.state, "security_service", None)
    if svc is None:
        svc = SecurityService(settings=request.app.state.settings)
        request.app.state.security_service = svc
    return svc


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> AuthenticatedPrincipal:
    """Verify Bearer access token (or local single-user mode when AUTH_ENABLED=false)."""
    settings = getattr(request.app.state, "settings", None)
    if settings is not None and not getattr(settings, "AUTH_ENABLED", True) and settings.APP_ENV != "production":
        return AuthenticatedPrincipal(
            user_id=_LOCAL_OWNER_UUID,
            email="owner@ifi.local",
            username="ifi_owner",
            status=UserStatus.ACTIVE,
            is_super_admin=True,
            roles=["SUPER_ADMIN"],
            permissions={p.value for p in PermissionCode},
        )

    if not authorization or not authorization.lower().startswith("bearer "):
        raise IFIException(
            status_code=401,
            error_code="AUTHENTICATION_REQUIRED",
            message="Valid Bearer authentication token is required.",
        )
    token = authorization[7:].strip()
    if not token:
        raise IFIException(
            status_code=401,
            error_code="AUTHENTICATION_REQUIRED",
            message="Valid Bearer authentication token is required.",
        )
    factory = request.app.state.db_session_factory
    svc = get_security_service(request)
    async with factory() as session:
        return await svc.verify_access_token(token=token, session=session)


def block_personal_scope(request: Request, principal: AuthenticatedPrincipal) -> None:
    """Only the owner may ask for PERSONAL-scope data: it holds single-user licensed feeds such as Upstox."""
    asked = {v.strip().upper() for v in request.query_params.getlist("scope")}
    if "PERSONAL" in asked and not principal.is_super_admin:
        raise IFIException(
            status_code=403,
            error_code="PERSONAL_SCOPE_FORBIDDEN",
            message="Personal-scope data is available only to the owner.",
        )


async def require_owner(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> AuthenticatedPrincipal:
    """Allow only the platform owner (SUPER_ADMIN)."""
    if not principal.is_super_admin:
        raise IFIException(
            status_code=403,
            error_code="OWNER_ONLY",
            message="Only the owner can use this endpoint.",
        )
    return principal


def require_permission(permission: PermissionCode | str) -> Callable[..., Any]:
    """Enforce that the authenticated user holds the required permission (deny-by-default)."""
    perm_code = permission.value if isinstance(permission, PermissionCode) else permission

    async def _checker(
        request: Request,
        principal: AuthenticatedPrincipal = Depends(get_current_user),
    ) -> AuthenticatedPrincipal:
        if principal.is_super_admin or perm_code in principal.permissions:
            block_personal_scope(request, principal)
            return principal
        factory = getattr(request.app.state, "db_session_factory", None)
        if factory is not None:
            svc = get_security_service(request)
            try:
                async with factory() as session:
                    await svc.record_audit(
                        session=session,
                        event_type=SecurityAuditEventType.UNAUTHORIZED_ACCESS,
                        actor_user_id=principal.user_id,
                        correlation_id=request.headers.get("X-Correlation-ID"),
                        outcome="denied",
                        details={"required_permission": perm_code, "path": request.url.path},
                    )
                    await session.commit()
            except Exception:
                pass
        raise IFIException(
            status_code=403,
            error_code="PERMISSION_DENIED",
            message=f"Permission '{perm_code}' is required.",
        )

    return _checker
