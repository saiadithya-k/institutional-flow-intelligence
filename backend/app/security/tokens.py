"""HS256 JWT token issuance, verification, and refresh-token hashing."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from typing import Any
from uuid import UUID, uuid4

from app.core.exceptions import IFIException


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def hash_refresh_token(token: str) -> str:
    """Hash a refresh token with SHA-256 before database storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _sign_hs256(signing_input: bytes, secret: str) -> bytes:
    return hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()


def encode_jwt(
    *,
    subject: str,
    token_type: str,
    secret: str,
    issuer: str,
    audience: str,
    expires_delta: timedelta,
    jti: str | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Create a signed HS256 JWT and return (token, jti, expires_at)."""
    now = datetime.now(timezone.utc)
    exp = now + expires_delta
    token_jti = jti or uuid4().hex
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "sub": subject,
        "iss": issuer,
        "aud": audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": token_jti,
        "token_type": token_type,
    }
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in {"password", "password_hash", "secret"}:
                payload[k] = v

    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig_b64 = _b64url_encode(_sign_hs256(signing_input, secret))
    return f"{h_b64}.{p_b64}.{sig_b64}", token_jti, exp


def decode_jwt(
    *,
    token: str,
    secret: str,
    issuer: str,
    audience: str,
    expected_type: str,
) -> dict[str, Any]:
    """Verify HS256 JWT signature, expiry, issuer, audience, subject, and token_type."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT.")
        h_b64, p_b64, s_b64 = parts
        header = json.loads(_b64url_decode(h_b64))
        if header.get("alg") != "HS256":
            raise ValueError("Unsupported JWT algorithm.")
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        expected_sig = _sign_hs256(signing_input, secret)
        actual_sig = _b64url_decode(s_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise ValueError("Invalid JWT signature.")
        payload = json.loads(_b64url_decode(p_b64))
    except Exception as exc:
        raise IFIException(
            status_code=401,
            error_code="INVALID_TOKEN",
            message="Authentication token is invalid or malformed.",
        ) from exc

    now_ts = int(datetime.now(timezone.utc).timestamp())
    if int(payload.get("exp", 0)) <= now_ts:
        raise IFIException(
            status_code=401,
            error_code="TOKEN_EXPIRED",
            message="Authentication token has expired.",
        )
    if payload.get("iss") != issuer or payload.get("aud") != audience:
        raise IFIException(
            status_code=401,
            error_code="INVALID_TOKEN_CLAIMS",
            message="Token issuer or audience validation failed.",
        )
    if payload.get("token_type") != expected_type:
        raise IFIException(
            status_code=401,
            error_code="INVALID_TOKEN_TYPE",
            message=f"Expected '{expected_type}' token.",
        )
    sub = payload.get("sub")
    if not sub:
        raise IFIException(
            status_code=401,
            error_code="INVALID_TOKEN_SUBJECT",
            message="Token subject is missing.",
        )
    try:
        UUID(str(sub))
    except ValueError as exc:
        raise IFIException(
            status_code=401,
            error_code="INVALID_TOKEN_SUBJECT",
            message="Token subject is invalid.",
        ) from exc
    return payload
