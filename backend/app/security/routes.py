"""FastAPI routes for M3.8 Authentication & Admin RBAC Management."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import IFIException
from app.database.session import get_db_session
from app.security.dependencies import get_current_user, get_security_service, require_permission
from app.security.enums import PermissionCode, RoleName
from app.security.rate_limit import AuthRateLimiter
from app.security.schemas import (
    AssignRoleRequest,
    AuthenticatedPrincipal,
    ChangePasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    UpdateUserStatusRequest,
)

auth_router = APIRouter(prefix="/auth", tags=["Authentication"])
admin_router = APIRouter(prefix="/admin", tags=["Security Administration"])


def _get_rate_limiter(request: Request) -> AuthRateLimiter:
    rl = getattr(request.app.state, "auth_rate_limiter", None)
    if rl is None:
        settings = getattr(request.app.state, "settings", None)
        rl = AuthRateLimiter(
            max_attempts=getattr(settings, "AUTH_RATE_LIMIT_MAX_ATTEMPTS", 20),
            window_seconds=getattr(settings, "AUTH_RATE_LIMIT_WINDOW_SECONDS", 60),
        )
        request.app.state.auth_rate_limiter = rl
    return rl


@auth_router.post("/register", summary="Register a new user (least-privilege VIEWER role)")
async def register(
    body: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    client_host = request.client.host if request.client else "unknown"
    _get_rate_limiter(request).check(f"register:{client_host}")
    if not request.app.state.settings.ALLOW_REGISTRATION:
        raise IFIException(
            status_code=403,
            error_code="REGISTRATION_CLOSED",
            message="Registration is closed. Ask the administrator.",
        )
    svc = get_security_service(request)
    try:
        profile = await svc.register_user(
            req=body,
            session=session,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        await session.commit()
        return profile.model_dump(mode="json")
    except Exception:
        await session.rollback()
        raise


@auth_router.post("/login", summary="Authenticate with username/email and password")
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    client_host = request.client.host if request.client else "unknown"
    _get_rate_limiter(request).check(f"login:{client_host}")
    svc = get_security_service(request)
    try:
        tokens = await svc.login(
            req=body,
            session=session,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        await session.commit()
        return tokens.model_dump(mode="json")
    except Exception:
        await session.commit()  # persist LOGIN_FAILURE audit record
        raise


@auth_router.post("/refresh", summary="Rotate refresh token and issue a fresh token pair")
async def refresh(
    body: RefreshRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    client_host = request.client.host if request.client else "unknown"
    _get_rate_limiter(request).check(f"refresh:{client_host}")
    svc = get_security_service(request)
    try:
        tokens = await svc.refresh_tokens(
            refresh_token=body.refresh_token,
            session=session,
            correlation_id=request.headers.get("X-Correlation-ID"),
        )
        await session.commit()
        return tokens.model_dump(mode="json")
    except Exception:
        await session.commit()  # persist TOKEN_REPLAY_DETECTED revocation/audit
        raise


@auth_router.post("/logout", summary="Revoke current access token and active refresh tokens")
async def logout(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    await svc.logout(
        principal=principal,
        session=session,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    await session.commit()
    return {"status": "logged_out"}


@auth_router.get("/me", summary="Get verified current user identity, roles, and permissions")
async def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    return {
        "user_id": str(principal.user_id),
        "email": principal.email,
        "username": principal.username,
        "status": principal.status.value,
        "is_super_admin": principal.is_super_admin,
        "roles": principal.roles,
        "permissions": sorted(principal.permissions),
    }


@auth_router.post("/change-password", summary="Change authenticated user's password")
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    await svc.change_password(
        principal=principal,
        req=body,
        session=session,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    await session.commit()
    return {"status": "password_updated"}


@admin_router.post("/users/{user_id}/roles", summary="Assign a role to a user (admin.roles.manage)")
async def assign_role(
    user_id: UUID,
    body: AssignRoleRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ADMIN_ROLES_MANAGE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    profile = await svc.assign_role(
        actor=principal,
        target_user_id=user_id,
        role_name=body.role_name,
        session=session,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    await session.commit()
    return profile.model_dump(mode="json")


@admin_router.delete("/users/{user_id}/roles/{role_name}", summary="Revoke a role from a user (admin.roles.manage)")
async def revoke_role(
    user_id: UUID,
    role_name: RoleName,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ADMIN_ROLES_MANAGE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    profile = await svc.revoke_role(
        actor=principal,
        target_user_id=user_id,
        role_name=role_name,
        session=session,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    await session.commit()
    return profile.model_dump(mode="json")


@admin_router.patch("/users/{user_id}/status", summary="Enable, disable, or suspend a user (admin.users.manage)")
async def update_user_status(
    user_id: UUID,
    body: UpdateUserStatusRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ADMIN_USERS_MANAGE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    profile = await svc.set_user_status(
        actor=principal,
        target_user_id=user_id,
        status=body.status,
        session=session,
        correlation_id=request.headers.get("X-Correlation-ID"),
    )
    await session.commit()
    return profile.model_dump(mode="json")


@admin_router.get("/audit-logs", summary="Query security audit log entries (admin.system.manage)")
async def list_security_audit_logs(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: AuthenticatedPrincipal = Depends(require_permission(PermissionCode.ADMIN_SYSTEM_MANAGE)),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    svc = get_security_service(request)
    items = await svc.list_audit_logs(limit=limit, offset=offset, session=session)
    return {"items": [i.model_dump(mode="json") for i in items], "total": len(items)}
