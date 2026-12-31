"""OIDC/JWT-compatible offline token verifier and RBAC policy for self-hosted team server."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from core.errors import ErrorCode, RedactionError

VALID_ROLES = {"uploader", "reviewer", "admin"}


@dataclass(frozen=True)
class TeamPrincipal:
    subject: str
    tenant_id: str
    role: str


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def issue_hs256_jwt(
    *,
    subject: str,
    tenant_id: str,
    role: str,
    secret: bytes,
    issuer: str = "secure-redaction-oidc",
    audience: str = "secure-redaction-team",
    ttl_sec: int = 3600,
) -> str:
    """Issue a signed HS256 JWT for local self-hosted or test OIDC emulation."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {
        "sub": subject,
        "tenant_id": tenant_id,
        "role": role,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": now + ttl_sec,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    c_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{c_b64}".encode("ascii")
    sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{h_b64}.{c_b64}.{sig}"


def verify_hs256_jwt(
    token: str,
    *,
    secret: bytes,
    expected_issuer: str = "secure-redaction-oidc",
    expected_audience: str = "secure-redaction-team",
) -> TeamPrincipal:
    """Verify HS256 JWT signature, exp, iss, aud, tenant_id, and role."""
    parts = token.split(".")
    if len(parts) != 3:
        raise RedactionError(ErrorCode.UNAUTHORIZED, "Malformed JWT")
    h_b64, c_b64, s_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64))
        claims: dict[str, Any] = json.loads(_b64url_decode(c_b64))
        sig_bytes = _b64url_decode(s_b64)
    except (ValueError, json.JSONDecodeError) as exc:
        raise RedactionError(ErrorCode.UNAUTHORIZED, f"Invalid JWT encoding: {exc}") from exc

    if header.get("alg") != "HS256":
        raise RedactionError(ErrorCode.UNAUTHORIZED, "Unsupported JWT algorithm")

    signing_input = f"{h_b64}.{c_b64}".encode("ascii")
    expected_sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(sig_bytes, expected_sig):
        raise RedactionError(ErrorCode.UNAUTHORIZED, "Invalid JWT signature")

    now = int(time.time())
    exp_raw = claims.get("exp")
    if not isinstance(exp_raw, (int, float)) or isinstance(exp_raw, bool) or int(exp_raw) <= now:
        raise RedactionError(ErrorCode.UNAUTHORIZED, "JWT expired or invalid exp claim")
    if claims.get("iss") != expected_issuer or claims.get("aud") != expected_audience:
        raise RedactionError(ErrorCode.UNAUTHORIZED, "Invalid JWT issuer or audience")

    sub_raw = claims.get("sub")
    tenant_raw = claims.get("tenant_id")
    role_raw = claims.get("role")
    if not isinstance(sub_raw, str) or not isinstance(tenant_raw, str) or not isinstance(role_raw, str):
        raise RedactionError(ErrorCode.FORBIDDEN, "JWT subject, tenant_id, and role must be strings")

    sub = sub_raw.strip()
    tenant_id = tenant_raw.strip()
    role = role_raw.strip()
    if not sub or not tenant_id or role not in VALID_ROLES:
        raise RedactionError(ErrorCode.FORBIDDEN, "Missing subject, tenant_id, or valid role")

    return TeamPrincipal(subject=sub, tenant_id=tenant_id, role=role)
