"""Pydantic v2 schemas for M3.8 Authentication, RBAC & Security Audit."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.security.enums import RoleName, UserStatus


class AuthenticatedPrincipal(BaseModel):
    user_id: UUID
    email: str
    username: str
    status: UserStatus
    is_super_admin: bool = False
    roles: list[str] = Field(default_factory=list)
    permissions: set[str] = Field(default_factory=set)
    token_jti: str = ""
    token_exp: datetime | None = None


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    identity: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int


class UserProfileResponse(BaseModel):
    user_id: UUID
    email: str
    username: str
    status: UserStatus
    is_super_admin: bool
    roles: list[str]
    permissions: list[str]
    last_login_at: datetime | None = None
    created_at: datetime


class AssignRoleRequest(BaseModel):
    role_name: RoleName


class UpdateUserStatusRequest(BaseModel):
    status: UserStatus


class SecurityAuditLogResponse(BaseModel):
    audit_id: UUID
    event_type: str
    actor_user_id: UUID | None = None
    target_user_id: UUID | None = None
    correlation_id: str | None = None
    outcome: str
    details: dict[str, Any]
    created_at: datetime
