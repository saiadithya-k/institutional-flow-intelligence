"""Comprehensive M3.8 Security, Authentication, RBAC, Ownership & Audit Tests."""

from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.main import create_app
from app.security.enums import PermissionCode, RoleName, SecurityAuditEventType, UserStatus
from app.security.models import SecurityAuditLogModel, SecurityUserModel, SecurityUserRoleModel
from app.security.passwords import hash_password, verify_password
from app.security.tokens import decode_jwt, encode_jwt

TEST_PG_URL = os.environ.get(
    "IFI_TEST_DATABASE_URL",
    "postgresql+asyncpg://ifi_user:ifi_dev_password@localhost:5433/ifi_db",
)
TEST_REDIS_URL = os.environ.get("IFI_TEST_REDIS_URL", "redis://localhost:6379/0")
TEST_JWT_SECRET = "m38-integration-test-secret-key-at-least-32-chars"


def _settings(**overrides) -> Settings:
    defaults = dict(
        APP_ENV="testing",
        DATABASE_URL=TEST_PG_URL,
        REDIS_URL=TEST_REDIS_URL,
        CORS_ORIGINS="http://localhost:3000",
        ENABLE_BACKGROUND_WORKERS=False,
        ENABLE_SCHEDULER_JOBS=False,
        ENABLE_LIVE_TRADING=False,
        ENABLE_PAPER_TRADING=True,
        JWT_SECRET_KEY=TEST_JWT_SECRET,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_secrets_validation_production_fails_closed() -> None:
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="production",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
            JWT_SECRET_KEY="too-short",
        )
    with pytest.raises(ValidationError):
        Settings(
            APP_ENV="production",
            DATABASE_URL=TEST_PG_URL,
            REDIS_URL=TEST_REDIS_URL,
        )


def test_password_hashing_and_token_expiration_verification() -> None:
    h = hash_password("StrongPass!2026")
    assert h.startswith("scrypt$")
    assert "StrongPass!2026" not in h
    assert verify_password("StrongPass!2026", h) is True
    assert verify_password("WrongPass!2026", h) is False

    # Expired token rejected
    tok, _, _ = encode_jwt(
        subject=str(uuid4()),
        token_type="access",
        secret=TEST_JWT_SECRET,
        issuer="ifi-platform",
        audience="ifi-api",
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(Exception):
        decode_jwt(
            token=tok,
            secret=TEST_JWT_SECRET,
            issuer="ifi-platform",
            audience="ifi-api",
            expected_type="access",
        )


@pytest.mark.real_auth
def test_auth_lifecycle_rbac_isolation_audit_and_live_guards() -> None:
    admin_email = f"super_{uuid4().hex[:8]}@ifi.local"
    admin_pw = "SuperAdmin!2026"
    app = create_app(
        _settings(
            SUPER_ADMIN_BOOTSTRAP_EMAIL=admin_email,
            SUPER_ADMIN_BOOTSTRAP_PASSWORD=admin_pw,
        )
    )
    u1_email = f"trader1_{uuid4().hex[:8]}@ifi.local"
    u1_name = f"trader1_{uuid4().hex[:6]}"
    u2_email = f"trader2_{uuid4().hex[:8]}@ifi.local"
    u2_name = f"trader2_{uuid4().hex[:6]}"
    pw = "UserPass!2026"

    with TestClient(app) as client:
        # 1. Public health probe works; protected endpoints fail closed (401)
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.get("/api/v1/monitoring/health").status_code == 401
        assert client.get("/api/v1/paper/accounts").status_code == 401
        assert client.get("/api/v1/backtesting/runs").status_code == 401

        # 2. Register u1 & u2 (default role: VIEWER)
        r_reg1 = client.post("/api/v1/auth/register", json={"email": u1_email, "username": u1_name, "password": pw})
        assert r_reg1.status_code == 200
        assert r_reg1.json()["roles"] == ["VIEWER"]
        u1_id = r_reg1.json()["user_id"]

        r_reg2 = client.post("/api/v1/auth/register", json={"email": u2_email, "username": u2_name, "password": pw})
        assert r_reg2.status_code == 200
        u2_id = r_reg2.json()["user_id"]

        # 3. Invalid password & unknown user fail cleanly without leaking hashes
        assert client.post("/api/v1/auth/login", json={"identity": u1_name, "password": "bad"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"identity": "nobody_xyz", "password": pw}).status_code == 401

        # 4. Login u1 (VIEWER) -> cannot access paper trading or admin endpoints (403)
        t1_pair = client.post("/api/v1/auth/login", json={"identity": u1_name, "password": pw}).json()
        h1 = {"Authorization": f"Bearer {t1_pair['access_token']}"}
        assert client.get("/api/v1/auth/me", headers=h1).status_code == 200
        assert client.post(
            "/api/v1/paper/accounts",
            headers=h1,
            json={"name": "ViewerBlocked", "base_currency": "INR", "initial_capital": 100000},
        ).status_code == 403
        # Role self-elevation blocked
        assert client.post(
            f"/api/v1/admin/users/{u1_id}/roles",
            headers=h1,
            json={"role_name": "SUPER_ADMIN"},
        ).status_code == 403

        # 5. Super admin logs in & assigns TRADER + ANALYST to u1 and TRADER to u2
        t_adm = client.post("/api/v1/auth/login", json={"identity": admin_email, "password": admin_pw}).json()
        h_adm = {"Authorization": f"Bearer {t_adm['access_token']}"}
        assert client.post(f"/api/v1/admin/users/{u1_id}/roles", headers=h_adm, json={"role_name": "TRADER"}).status_code == 200
        assert client.post(f"/api/v1/admin/users/{u1_id}/roles", headers=h_adm, json={"role_name": "ANALYST"}).status_code == 200
        assert client.post(f"/api/v1/admin/users/{u2_id}/roles", headers=h_adm, json={"role_name": "TRADER"}).status_code == 200

        # Refresh token rotation & replay detection
        r_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": t1_pair["refresh_token"]})
        assert r_ref.status_code == 200
        t1_new = r_ref.json()
        h1 = {"Authorization": f"Bearer {t1_new['access_token']}"}
        # Replaying old refresh token must fail with 401 and revoke token family
        r_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": t1_pair["refresh_token"]})
        assert r_replay.status_code == 401
        assert r_replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSE_DETECTED"

        # 6. u1 creates paper account & backtest run; forged X-IFI-Owner rejected; u2 cross-access rejected
        t2_pair = client.post("/api/v1/auth/login", json={"identity": u2_name, "password": pw}).json()
        h2 = {"Authorization": f"Bearer {t2_pair['access_token']}"}

        # Forged owner header rejected (403)
        r_forged = client.post(
            "/api/v1/paper/accounts",
            headers={**h1, "X-IFI-Owner": str(u2_id)},
            json={"name": "Forged", "base_currency": "INR", "initial_capital": 100000},
        )
        assert r_forged.status_code == 403
        assert r_forged.json()["error"]["code"] == "FORGED_OWNER_HEADER"

        r_acct1 = client.post(
            "/api/v1/paper/accounts",
            headers=h1,
            json={"name": "U1-Paper", "base_currency": "INR", "initial_capital": 500000},
        )
        assert r_acct1.status_code == 200
        acct1_id = r_acct1.json()["account_id"]

        # Cross-account paper & risk access rejected (403)
        assert client.get(f"/api/v1/paper/accounts/{acct1_id}", headers=h2).status_code == 403
        assert client.get(f"/api/v1/risk/portfolio/{acct1_id}", headers=h2).status_code == 403

        # Backtest run ownership isolation
        t0 = datetime(2026, 1, 1, 9, 15, tzinfo=timezone.utc)
        candles = [
            {
                "symbol": "RELIANCE",
                "open_time": (t0 + timedelta(days=i)).isoformat(),
                "close_time": (t0 + timedelta(days=i, hours=6)).isoformat(),
                "open": 100 + i,
                "high": 105 + i,
                "low": 98 + i,
                "close": 102 + i,
                "volume": 10000,
                "provider_code": "NSE_BSE_PUBLIC",
                "is_synthetic": True,
            }
            for i in range(10)
        ]
        r_bt = client.post(
            "/api/v1/backtesting/runs",
            headers=h1,
            json={
                "idempotency_key": f"m38-bt-{uuid4().hex[:8]}",
                "provider_code": "NSE_BSE_PUBLIC",
                "access_scope": "TEAM",
                "is_synthetic": True,
                "config": {
                    "name": "M38-Isolation-BT",
                    "market": "NSE",
                    "symbols": ["RELIANCE"],
                    "timeframe": "1d",
                    "start_time": t0.isoformat(),
                    "end_time": (t0 + timedelta(days=11)).isoformat(),
                    "initial_capital": 100000,
                },
                "candles": candles,
                "signals": [],
            },
        )
        assert r_bt.status_code == 200
        bt_run_id = r_bt.json()["run_id"]
        # u2 (TRADER has backtesting.read) cannot access u1's backtest run (403)
        assert client.get(f"/api/v1/backtesting/runs/{bt_run_id}", headers=h2).status_code == 403

        # 7. Logout revokes access token immediately
        assert client.post("/api/v1/auth/logout", headers=h1).status_code == 200
        assert client.get("/api/v1/auth/me", headers=h1).status_code == 401

        # 8. Disable u2 -> login rejected (403)
        assert client.patch(
            f"/api/v1/admin/users/{u2_id}/status",
            headers=h_adm,
            json={"status": "DISABLED"},
        ).status_code == 200
        assert client.post("/api/v1/auth/login", json={"identity": u2_name, "password": pw}).status_code == 403

        # 9. Audit logs accessible to SUPER_ADMIN & contain no plaintext passwords/tokens
        r_audit = client.get("/api/v1/admin/audit-logs?limit=50", headers=h_adm)
        assert r_audit.status_code == 200
        audit_text = str(r_audit.json())
        assert pw not in audit_text
        assert admin_pw not in audit_text
        assert t1_new["access_token"] not in audit_text

        # 10. Live trading remains permanently blocked even for SUPER_ADMIN
        assert client.post("/api/v1/trading/orders", headers=h_adm, json={}).status_code == 403
        assert client.post("/api/v1/paper/live-orders", headers=h_adm, json={}).status_code == 403
