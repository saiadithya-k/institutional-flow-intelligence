"""Least-privilege RBAC role-to-permission mappings."""

from app.security.enums import PermissionCode, RoleName

ROLE_DESCRIPTIONS: dict[RoleName, str] = {
    RoleName.SUPER_ADMIN: "Full platform administration including role and system governance.",
    RoleName.ADMIN: "User and provider administration plus operational monitoring.",
    RoleName.ANALYST: "Market data, flow, fundamentals, evidence, backtesting, and monitoring read.",
    RoleName.TRADER: "Market data, flow, risk, paper trading, and backtesting read.",
    RoleName.VIEWER: "Read-only access to market data, institutional flow, and fundamentals.",
}

ROLE_PERMISSIONS: dict[RoleName, frozenset[PermissionCode]] = {
    RoleName.VIEWER: frozenset(
        {
            PermissionCode.MARKET_READ,
            PermissionCode.MARKET_HISTORY_READ,
            PermissionCode.FLOW_READ,
            PermissionCode.FUNDAMENTALS_READ,
            PermissionCode.EVIDENCE_READ,
        }
    ),
    RoleName.ANALYST: frozenset(
        {
            PermissionCode.MARKET_READ,
            PermissionCode.MARKET_HISTORY_READ,
            PermissionCode.FLOW_READ,
            PermissionCode.FUNDAMENTALS_READ,
            PermissionCode.EVIDENCE_READ,
            PermissionCode.BACKTESTING_READ,
            PermissionCode.BACKTESTING_CREATE,
            PermissionCode.MONITORING_READ,
        }
    ),
    RoleName.TRADER: frozenset(
        {
            PermissionCode.MARKET_READ,
            PermissionCode.MARKET_HISTORY_READ,
            PermissionCode.FLOW_READ,
            PermissionCode.FUNDAMENTALS_READ,
            PermissionCode.EVIDENCE_READ,
            PermissionCode.BACKTESTING_READ,
            PermissionCode.PAPER_READ,
            PermissionCode.PAPER_CREATE,
            PermissionCode.RISK_READ,
        }
    ),
    RoleName.ADMIN: frozenset(
        {
            PermissionCode.MARKET_READ,
            PermissionCode.MARKET_HISTORY_READ,
            PermissionCode.FLOW_READ,
            PermissionCode.FUNDAMENTALS_READ,
            PermissionCode.EVIDENCE_READ,
            PermissionCode.BACKTESTING_READ,
            PermissionCode.MONITORING_READ,
            PermissionCode.AGENTS_READ,
            PermissionCode.ADMIN_USERS_MANAGE,
            PermissionCode.ADMIN_PROVIDERS_MANAGE,
        }
    ),
    RoleName.SUPER_ADMIN: frozenset(PermissionCode),
}


def permissions_for_roles(role_names: list[str]) -> set[str]:
    """Compute the union of permission codes granted by the given roles."""
    perms: set[str] = set()
    for r in role_names:
        try:
            role_enum = RoleName(r)
        except ValueError:
            continue
        perms.update(p.value for p in ROLE_PERMISSIONS[role_enum])
    return perms
