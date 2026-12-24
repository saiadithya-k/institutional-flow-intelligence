# IFI M3.8 — Authentication Architecture

## 1. Password Security (`backend/app/security/passwords.py`)
- Uses `hashlib.scrypt` (`N=16384`, `r=8`, `p=1`, `dklen=64`) with a per-password 16-byte random salt (`secrets.token_bytes(16)`) and constant-time verification (`hmac.compare_digest`).
- Plaintext passwords and hashes are never logged or returned in API responses.

## 2. Token Security (`backend/app/security/tokens.py`)
- Issues HS256 JWTs (`access` and `refresh`) with `sub`, `iss`, `aud`, `iat`, `exp`, `jti`, and `token_type` claims.
- `JWT_SECRET_KEY` (>= 32 chars) is mandatory in `APP_ENV=production` (fails closed at startup via `Settings.validate_security_secrets`).
- Refresh tokens are stored as SHA-256 hashes (`security_refresh_tokens`) with rotation (`replaced_by_jti`) and family revocation on replay detection (`REFRESH_TOKEN_REUSE_DETECTED`).
- Logout revokes the access token `jti` (`security_revoked_tokens`) and all active refresh tokens for the user.

## 3. Authentication Endpoints (`backend/app/security/routes.py`)
- `POST /api/v1/auth/register` (rate-limited, assigns least-privilege `VIEWER` role)
- `POST /api/v1/auth/login` (rate-limited, rejects `DISABLED`/`SUSPENDED` accounts)
- `POST /api/v1/auth/refresh` (rate-limited, rotating refresh + replay detection)
- `POST /api/v1/auth/logout` (authenticated, revokes access + refresh tokens)
- `GET /api/v1/auth/me` (authenticated principal & permissions)
- `POST /api/v1/auth/change-password` (authenticated, revokes refresh tokens)
