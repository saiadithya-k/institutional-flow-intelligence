"""Enumerations for M3.8 Authentication, RBAC & Security Audit."""

from enum import Enum


class RoleName(str, Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    ANALYST = "ANALYST"
    TRADER = "TRADER"
    VIEWER = "VIEWER"


class PermissionCode(str, Enum):
    MARKET_READ = "market.read"
    MARKET_HISTORY_READ = "market.history.read"
    FLOW_READ = "flow.read"
    FUNDAMENTALS_READ = "fundamentals.read"
    EVIDENCE_READ = "evidence.read"
    BACKTESTING_READ = "backtesting.read"
    BACKTESTING_CREATE = "backtesting.create"
    PAPER_READ = "paper.read"
    PAPER_CREATE = "paper.create"
    RISK_READ = "risk.read"
    MONITORING_READ = "monitoring.read"
    AGENTS_READ = "agents.read"
    ADMIN_USERS_MANAGE = "admin.users.manage"
    ADMIN_ROLES_MANAGE = "admin.roles.manage"
    ADMIN_PROVIDERS_MANAGE = "admin.providers.manage"
    ADMIN_SYSTEM_MANAGE = "admin.system.manage"


class UserStatus(str, Enum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    SUSPENDED = "SUSPENDED"


class SecurityAuditEventType(str, Enum):
    LOGIN_SUCCESS = "LOGIN_SUCCESS"
    LOGIN_FAILURE = "LOGIN_FAILURE"
    LOGOUT = "LOGOUT"
    TOKEN_REFRESH = "TOKEN_REFRESH"
    TOKEN_REVOKED = "TOKEN_REVOKED"
    TOKEN_REPLAY_DETECTED = "TOKEN_REPLAY_DETECTED"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"
    USER_CREATED = "USER_CREATED"
    USER_STATUS_CHANGED = "USER_STATUS_CHANGED"
    ROLE_ASSIGNED = "ROLE_ASSIGNED"
    ROLE_REVOKED = "ROLE_REVOKED"
    UNAUTHORIZED_ACCESS = "UNAUTHORIZED_ACCESS"
    CROSS_ACCOUNT_ACCESS = "CROSS_ACCOUNT_ACCESS"
    ADMIN_ACTION = "ADMIN_ACTION"
    LIVE_TRADING_BLOCKED = "LIVE_TRADING_BLOCKED"
