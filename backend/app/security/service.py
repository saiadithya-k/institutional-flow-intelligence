"""Service layer for M3.8 Authentication, RBAC, Token Rotation & Security Audit."""

from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.security.enums import PermissionCode, RoleName, SecurityAuditEventType, UserStatus
from app.security.models import (
    SecurityAuditLogModel,
    SecurityPermissionModel,
    SecurityRefreshTokenModel,
    SecurityRevokedTokenModel,
    SecurityRoleModel,
    SecurityRolePermissionModel,
    SecurityUserModel,
    SecurityUserRoleModel,
)
from app.security.passwords import hash_password, verify_password
from app.security.permissions import ROLE_DESCRIPTIONS, ROLE_PERMISSIONS, permissions_for_roles
from app.security.schemas import (
    AuthenticatedPrincipal,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    SecurityAuditLogResponse,
    TokenPairResponse,
    UserProfileResponse,
)
from app.security.tokens import decode_jwt, encode_jwt, hash_refresh_token

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {"password", "password_hash", "access_token", "refresh_token", "secret", "authorization"}


def _sanitize_details(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    return {
        k: ("[REDACTED]" if k.lower() in _SENSITIVE_KEYS else v)
        for k, v in details.items()
    }


class SecurityService:
    """Handles user lifecycle, scrypt passwords, HS256 JWTs, refresh rotation, RBAC, and audit logs."""

    def __init__(self, *, settings: Settings) -> None:
        self.settings = settings

    @property
    def _secret(self) -> str:
        assert self.settings.JWT_SECRET_KEY is not None
        return self.settings.JWT_SECRET_KEY.get_secret_value()

    async def seed_rbac(self, session: AsyncSession) -> None:
        """Idempotently seed default roles and permissions."""
        for role in RoleName:
            existing = (
                await session.execute(select(SecurityRoleModel).where(SecurityRoleModel.name == role.value))
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    SecurityRoleModel(
                        name=role.value,
                        description=ROLE_DESCRIPTIONS[role],
                    )
                )
        for perm in PermissionCode:
            existing_p = (
                await session.execute(
                    select(SecurityPermissionModel).where(SecurityPermissionModel.code == perm.value)
                )
            ).scalar_one_or_none()
            if existing_p is None:
                session.add(SecurityPermissionModel(code=perm.value, description=perm.value))
        for role, perms in ROLE_PERMISSIONS.items():
            for perm in perms:
                existing_rp = (
                    await session.execute(
                        select(SecurityRolePermissionModel).where(
                            SecurityRolePermissionModel.role_name == role.value,
                            SecurityRolePermissionModel.permission_code == perm.value,
                        )
                    )
                ).scalar_one_or_none()
                if existing_rp is None:
                    session.add(
                        SecurityRolePermissionModel(
                            role_name=role.value,
                            permission_code=perm.value,
                        )
                    )
        await session.flush()

    async def bootstrap_super_admin_if_configured(self, session: AsyncSession) -> None:
        """Controlled deployment bootstrap for SUPER_ADMIN via env vars only."""
        email = self.settings.SUPER_ADMIN_BOOTSTRAP_EMAIL
        pw = self.settings.SUPER_ADMIN_BOOTSTRAP_PASSWORD
        if not email or not pw:
            return
        await self.seed_rbac(session)
        uname = email.lower().split("@")[0][:64] or "super_admin"
        existing = (
            await session.execute(
                select(SecurityUserModel).where(
                    (SecurityUserModel.email == email.lower()) | (SecurityUserModel.username == uname)
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return
        uid = uuid4()
        user = SecurityUserModel(
            user_id=uid,
            email=email.lower(),
            username=uname,
            password_hash=hash_password(pw.get_secret_value()),
            status=UserStatus.ACTIVE.value,
            is_super_admin=True,
        )
        session.add(user)
        session.add(SecurityUserRoleModel(user_id=uid, role_name=RoleName.SUPER_ADMIN.value))
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.USER_CREATED,
            actor_user_id=uid,
            target_user_id=uid,
            outcome="success",
            details={"bootstrap_super_admin": True},
        )
        await session.flush()

    async def record_audit(
        self,
        *,
        session: AsyncSession,
        event_type: SecurityAuditEventType,
        actor_user_id: UUID | None = None,
        target_user_id: UUID | None = None,
        correlation_id: str | None = None,
        outcome: str = "success",
        details: dict[str, Any] | None = None,
    ) -> None:
        rec = SecurityAuditLogModel(
            audit_id=uuid4(),
            event_type=event_type.value,
            actor_user_id=actor_user_id,
            target_user_id=target_user_id,
            correlation_id=correlation_id,
            outcome=outcome,
            details=_sanitize_details(details),
        )
        session.add(rec)
        await session.flush()

    async def _user_roles(self, user_id: UUID, session: AsyncSession) -> list[str]:
        rows = (
            await session.execute(
                select(SecurityUserRoleModel.role_name).where(SecurityUserRoleModel.user_id == user_id)
            )
        ).scalars().all()
        return sorted(set(rows))

    async def register_user(
        self,
        *,
        req: RegisterRequest,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> UserProfileResponse:
        await self.seed_rbac(session)
        email_norm = req.email.lower().strip()
        user_norm = req.username.strip()
        dup = (
            await session.execute(
                select(SecurityUserModel).where(
                    (SecurityUserModel.email == email_norm) | (SecurityUserModel.username == user_norm)
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise IFIException(
                status_code=409,
                error_code="USER_ALREADY_EXISTS",
                message="A user with that email or username already exists.",
            )

        uid = uuid4()
        user = SecurityUserModel(
            user_id=uid,
            email=email_norm,
            username=user_norm,
            password_hash=hash_password(req.password),
            status=UserStatus.ACTIVE.value,
            is_super_admin=False,
        )
        session.add(user)
        # Least-privilege default role on public registration: VIEWER
        session.add(SecurityUserRoleModel(user_id=uid, role_name=RoleName.VIEWER.value))
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.USER_CREATED,
            actor_user_id=uid,
            target_user_id=uid,
            correlation_id=correlation_id,
            outcome="success",
            details={"username": user_norm, "default_role": RoleName.VIEWER.value},
        )
        await session.flush()
        roles = [RoleName.VIEWER.value]
        return UserProfileResponse(
            user_id=uid,
            email=user.email,
            username=user.username,
            status=UserStatus(user.status),
            is_super_admin=user.is_super_admin,
            roles=roles,
            permissions=sorted(permissions_for_roles(roles)),
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    async def _issue_token_pair(
        self,
        *,
        user: SecurityUserModel,
        family_id: str,
        session: AsyncSession,
    ) -> TokenPairResponse:
        roles = await self._user_roles(user.user_id, session)
        access_tok, _, _ = encode_jwt(
            subject=str(user.user_id),
            token_type="access",
            secret=self._secret,
            issuer=self.settings.JWT_ISSUER,
            audience=self.settings.JWT_AUDIENCE,
            expires_delta=timedelta(minutes=self.settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES),
            extra_claims={"roles": roles, "username": user.username},
        )
        refresh_tok, ref_jti, ref_exp = encode_jwt(
            subject=str(user.user_id),
            token_type="refresh",
            secret=self._secret,
            issuer=self.settings.JWT_ISSUER,
            audience=self.settings.JWT_AUDIENCE,
            expires_delta=timedelta(days=self.settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS),
            extra_claims={"family_id": family_id},
        )
        session.add(
            SecurityRefreshTokenModel(
                jti=ref_jti,
                user_id=user.user_id,
                token_hash=hash_refresh_token(refresh_tok),
                family_id=family_id,
                is_revoked=False,
                expires_at=ref_exp,
            )
        )
        await session.flush()
        return TokenPairResponse(
            access_token=access_tok,
            refresh_token=refresh_tok,
            expires_in_seconds=self.settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    async def login(
        self,
        *,
        req: LoginRequest,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> TokenPairResponse:
        ident = req.identity.strip()
        user = (
            await session.execute(
                select(SecurityUserModel).where(
                    (SecurityUserModel.email == ident.lower()) | (SecurityUserModel.username == ident)
                )
            )
        ).scalar_one_or_none()
        if user is None or not verify_password(req.password, user.password_hash):
            await self.record_audit(
                session=session,
                event_type=SecurityAuditEventType.LOGIN_FAILURE,
                actor_user_id=user.user_id if user else None,
                correlation_id=correlation_id,
                outcome="denied",
                details={"reason": "invalid_credentials"},
            )
            raise IFIException(
                status_code=401,
                error_code="INVALID_CREDENTIALS",
                message="Invalid username/email or password.",
            )
        if user.status != UserStatus.ACTIVE.value:
            await self.record_audit(
                session=session,
                event_type=SecurityAuditEventType.LOGIN_FAILURE,
                actor_user_id=user.user_id,
                correlation_id=correlation_id,
                outcome="denied",
                details={"reason": f"account_{user.status.lower()}"},
            )
            raise IFIException(
                status_code=403,
                error_code="USER_ACCOUNT_INACTIVE",
                message="User account is disabled or suspended.",
            )

        user.last_login_at = datetime.now(timezone.utc)
        pair = await self._issue_token_pair(user=user, family_id=uuid4().hex, session=session)
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.LOGIN_SUCCESS,
            actor_user_id=user.user_id,
            correlation_id=correlation_id,
            outcome="success",
        )
        return pair

    async def refresh_tokens(
        self,
        *,
        refresh_token: str,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> TokenPairResponse:
        payload = decode_jwt(
            token=refresh_token,
            secret=self._secret,
            issuer=self.settings.JWT_ISSUER,
            audience=self.settings.JWT_AUDIENCE,
            expected_type="refresh",
        )
        jti = str(payload["jti"])
        uid = UUID(str(payload["sub"]))
        tok_hash = hash_refresh_token(refresh_token)
        rec = (
            await session.execute(
                select(SecurityRefreshTokenModel).where(SecurityRefreshTokenModel.jti == jti)
            )
        ).scalar_one_or_none()
        if rec is None or rec.token_hash != tok_hash:
            raise IFIException(
                status_code=401,
                error_code="INVALID_REFRESH_TOKEN",
                message="Refresh token is invalid.",
            )
        if rec.is_revoked:
            # Refresh-token reuse/replay detected -> revoke entire token family
            await session.execute(
                update(SecurityRefreshTokenModel)
                .where(SecurityRefreshTokenModel.family_id == rec.family_id)
                .values(is_revoked=True)
            )
            await self.record_audit(
                session=session,
                event_type=SecurityAuditEventType.TOKEN_REPLAY_DETECTED,
                actor_user_id=uid,
                correlation_id=correlation_id,
                outcome="denied",
                details={"family_id": rec.family_id},
            )
            raise IFIException(
                status_code=401,
                error_code="REFRESH_TOKEN_REUSE_DETECTED",
                message="Refresh token reuse detected; session family revoked.",
            )

        user = (
            await session.execute(select(SecurityUserModel).where(SecurityUserModel.user_id == uid))
        ).scalar_one_or_none()
        if user is None or user.status != UserStatus.ACTIVE.value:
            raise IFIException(
                status_code=403,
                error_code="USER_ACCOUNT_INACTIVE",
                message="User account is inactive.",
            )

        rec.is_revoked = True
        new_pair = await self._issue_token_pair(user=user, family_id=rec.family_id, session=session)
        new_payload = decode_jwt(
            token=new_pair.refresh_token,
            secret=self._secret,
            issuer=self.settings.JWT_ISSUER,
            audience=self.settings.JWT_AUDIENCE,
            expected_type="refresh",
        )
        rec.replaced_by_jti = str(new_payload["jti"])
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.TOKEN_REFRESH,
            actor_user_id=uid,
            correlation_id=correlation_id,
            outcome="success",
        )
        return new_pair

    async def logout(
        self,
        *,
        principal: AuthenticatedPrincipal,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> None:
        if principal.token_jti:
            existing = (
                await session.execute(
                    select(SecurityRevokedTokenModel).where(
                        SecurityRevokedTokenModel.jti == principal.token_jti
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    SecurityRevokedTokenModel(
                        jti=principal.token_jti,
                        user_id=principal.user_id,
                        expires_at=principal.token_exp or (datetime.now(timezone.utc) + timedelta(hours=1)),
                    )
                )
        await session.execute(
            update(SecurityRefreshTokenModel)
            .where(SecurityRefreshTokenModel.user_id == principal.user_id)
            .values(is_revoked=True)
        )
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.LOGOUT,
            actor_user_id=principal.user_id,
            correlation_id=correlation_id,
            outcome="success",
        )

    async def change_password(
        self,
        *,
        principal: AuthenticatedPrincipal,
        req: ChangePasswordRequest,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> None:
        user = (
            await session.execute(
                select(SecurityUserModel).where(SecurityUserModel.user_id == principal.user_id)
            )
        ).scalar_one_or_none()
        if user is None or not verify_password(req.current_password, user.password_hash):
            raise IFIException(
                status_code=401,
                error_code="INVALID_CREDENTIALS",
                message="Current password is incorrect.",
            )
        user.password_hash = hash_password(req.new_password)
        await session.execute(
            update(SecurityRefreshTokenModel)
            .where(SecurityRefreshTokenModel.user_id == principal.user_id)
            .values(is_revoked=True)
        )
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.PASSWORD_CHANGED,
            actor_user_id=principal.user_id,
            target_user_id=principal.user_id,
            correlation_id=correlation_id,
            outcome="success",
        )

    async def verify_access_token(
        self, *, token: str, session: AsyncSession
    ) -> AuthenticatedPrincipal:
        payload = decode_jwt(
            token=token,
            secret=self._secret,
            issuer=self.settings.JWT_ISSUER,
            audience=self.settings.JWT_AUDIENCE,
            expected_type="access",
        )
        jti = str(payload["jti"])
        uid = UUID(str(payload["sub"]))
        revoked = (
            await session.execute(
                select(SecurityRevokedTokenModel).where(SecurityRevokedTokenModel.jti == jti)
            )
        ).scalar_one_or_none()
        if revoked is not None:
            raise IFIException(
                status_code=401,
                error_code="TOKEN_REVOKED",
                message="Authentication token has been revoked.",
            )
        user = (
            await session.execute(select(SecurityUserModel).where(SecurityUserModel.user_id == uid))
        ).scalar_one_or_none()
        if user is None or user.status != UserStatus.ACTIVE.value:
            raise IFIException(
                status_code=401,
                error_code="USER_ACCOUNT_INACTIVE",
                message="User account is inactive or missing.",
            )
        roles = await self._user_roles(uid, session)
        perms = permissions_for_roles(roles)
        return AuthenticatedPrincipal(
            user_id=uid,
            email=user.email,
            username=user.username,
            status=UserStatus(user.status),
            is_super_admin=user.is_super_admin,
            roles=roles,
            permissions=perms,
            token_jti=jti,
            token_exp=datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc),
        )

    async def assign_role(
        self,
        *,
        actor: AuthenticatedPrincipal,
        target_user_id: UUID,
        role_name: RoleName,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> UserProfileResponse:
        if actor.user_id == target_user_id and not actor.is_super_admin:
            raise IFIException(
                status_code=403,
                error_code="SELF_ROLE_ELEVATION_FORBIDDEN",
                message="Users cannot elevate or modify their own roles.",
            )
        if role_name == RoleName.SUPER_ADMIN and not actor.is_super_admin:
            raise IFIException(
                status_code=403,
                error_code="SUPER_ADMIN_REQUIRED",
                message="Only SUPER_ADMIN can assign the SUPER_ADMIN role.",
            )
        user = (
            await session.execute(select(SecurityUserModel).where(SecurityUserModel.user_id == target_user_id))
        ).scalar_one_or_none()
        if user is None:
            raise IFIException(status_code=404, error_code="USER_NOT_FOUND", message="User not found.")
        await self.seed_rbac(session)
        existing = (
            await session.execute(
                select(SecurityUserRoleModel).where(
                    SecurityUserRoleModel.user_id == target_user_id,
                    SecurityUserRoleModel.role_name == role_name.value,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                SecurityUserRoleModel(
                    user_id=target_user_id,
                    role_name=role_name.value,
                    assigned_by=actor.user_id,
                )
            )
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.ROLE_ASSIGNED,
            actor_user_id=actor.user_id,
            target_user_id=target_user_id,
            correlation_id=correlation_id,
            outcome="success",
            details={"role_name": role_name.value},
        )
        await session.flush()
        roles = await self._user_roles(target_user_id, session)
        return UserProfileResponse(
            user_id=user.user_id,
            email=user.email,
            username=user.username,
            status=UserStatus(user.status),
            is_super_admin=user.is_super_admin,
            roles=roles,
            permissions=sorted(permissions_for_roles(roles)),
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    async def revoke_role(
        self,
        *,
        actor: AuthenticatedPrincipal,
        target_user_id: UUID,
        role_name: RoleName,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> UserProfileResponse:
        if role_name == RoleName.SUPER_ADMIN and not actor.is_super_admin:
            raise IFIException(
                status_code=403,
                error_code="SUPER_ADMIN_REQUIRED",
                message="Only SUPER_ADMIN can revoke the SUPER_ADMIN role.",
            )
        user = (
            await session.execute(select(SecurityUserModel).where(SecurityUserModel.user_id == target_user_id))
        ).scalar_one_or_none()
        if user is None:
            raise IFIException(status_code=404, error_code="USER_NOT_FOUND", message="User not found.")
        row = (
            await session.execute(
                select(SecurityUserRoleModel).where(
                    SecurityUserRoleModel.user_id == target_user_id,
                    SecurityUserRoleModel.role_name == role_name.value,
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            await session.delete(row)
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.ROLE_REVOKED,
            actor_user_id=actor.user_id,
            target_user_id=target_user_id,
            correlation_id=correlation_id,
            outcome="success",
            details={"role_name": role_name.value},
        )
        await session.flush()
        roles = await self._user_roles(target_user_id, session)
        return UserProfileResponse(
            user_id=user.user_id,
            email=user.email,
            username=user.username,
            status=UserStatus(user.status),
            is_super_admin=user.is_super_admin,
            roles=roles,
            permissions=sorted(permissions_for_roles(roles)),
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    async def set_user_status(
        self,
        *,
        actor: AuthenticatedPrincipal,
        target_user_id: UUID,
        status: UserStatus,
        session: AsyncSession,
        correlation_id: str | None = None,
    ) -> UserProfileResponse:
        user = (
            await session.execute(select(SecurityUserModel).where(SecurityUserModel.user_id == target_user_id))
        ).scalar_one_or_none()
        if user is None:
            raise IFIException(status_code=404, error_code="USER_NOT_FOUND", message="User not found.")
        user.status = status.value
        if status != UserStatus.ACTIVE:
            await session.execute(
                update(SecurityRefreshTokenModel)
                .where(SecurityRefreshTokenModel.user_id == target_user_id)
                .values(is_revoked=True)
            )
        await self.record_audit(
            session=session,
            event_type=SecurityAuditEventType.USER_STATUS_CHANGED,
            actor_user_id=actor.user_id,
            target_user_id=target_user_id,
            correlation_id=correlation_id,
            outcome="success",
            details={"status": status.value},
        )
        await session.flush()
        roles = await self._user_roles(target_user_id, session)
        return UserProfileResponse(
            user_id=user.user_id,
            email=user.email,
            username=user.username,
            status=UserStatus(user.status),
            is_super_admin=user.is_super_admin,
            roles=roles,
            permissions=sorted(permissions_for_roles(roles)),
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    async def list_audit_logs(
        self, *, limit: int = 100, offset: int = 0, session: AsyncSession
    ) -> list[SecurityAuditLogResponse]:
        rows = (
            await session.execute(
                select(SecurityAuditLogModel)
                .order_by(SecurityAuditLogModel.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            SecurityAuditLogResponse(
                audit_id=r.audit_id,
                event_type=r.event_type,
                actor_user_id=r.actor_user_id,
                target_user_id=r.target_user_id,
                correlation_id=r.correlation_id,
                outcome=r.outcome,
                details=r.details,
                created_at=r.created_at,
            )
            for r in rows
        ]
