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


def require_permission(permission: PermissionCode | str) -> Callable[..., Any]:
    """Enforce that the authenticated user holds the required permission (deny-by-default)."""
    perm_code = permission.value if isinstance(permission, PermissionCode) else permission

    async def _checker(
        request: Request,
        principal: AuthenticatedPrincipal = Depends(get_current_user),
    ) -> AuthenticatedPrincipal:
        if principal.is_super_admin or perm_code in principal.permissions:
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
