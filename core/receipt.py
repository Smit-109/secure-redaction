"""Privacy-preserving minimal receipts with optional Ed25519 signing and verification."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import jsonschema
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
    load_pem_public_key,
)

from core import VERIFIER_VERSION
from core.errors import ErrorCode, RedactionError
from core.storage import sha256_file
from core.verify import VerificationReport

RECEIPT_SCHEMA_PATH = files("core") / "schemas" / "receipt.schema.json"

DEFAULT_LIMITATIONS = [
    (
        "High-assurance raster mode removes selectable text and document structure tags "
        "(accessibility tradeoff)."
    ),
    (
        "Verification checks output structure, absence of source streams/metadata/text, "
        "and burned mask pixel regions."
    ),
    (
        "Verification does not prove that all sensitive information in the source document "
        "was selected for redaction."
    ),
]


def _canonical_receipt_bytes(receipt: dict[str, Any]) -> bytes:
    """Deterministic canonical JSON of receipt payload excluding signature field."""
    payload = {k: v for k, v in receipt.items() if k != "signature"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def generate_ed25519_keypair(private_key_path: Path, public_key_path: Path) -> str:
    """Generate an Ed25519 keypair for optional local receipt signing."""
    import os

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    pub_pem = pub.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    fd = os.open(private_key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(priv_pem)
    except Exception:
        raise
    public_key_path.write_bytes(pub_pem)
    return f"ed25519-{uuid.uuid4().hex[:8]}"


def build_public_receipt(
    *,
    output_path: Path,
    output_format: str,
    page_count: int,
    redaction_region_count: int,
    policy_id: str,
    policy_version: str,
    verification: VerificationReport,
    coverage: dict[str, int] | None = None,
    signing_private_key_path: Path | None = None,
    key_id: str = "local-ed25519",
) -> dict[str, Any]:
    """Create a minimal privacy-preserving receipt without source name, hash, text, or coords."""
    output_hash = sha256_file(output_path)
    cov = coverage or {
        "pages_total": page_count,
        "pages_ocr_attempted": 0,
        "pages_ocr_low_confidence": 0,
        "pages_unsupported": 0,
    }
    receipt: dict[str, Any] = {
        "schema_version": "1.0.0",
        "receipt_id": f"rcpt-{uuid.uuid4().hex[:16]}",
        "created_at": datetime.now(UTC).isoformat(),
        "mode": "high_assurance_raster",
        "output_sha256": output_hash,
        "output_format": output_format,
        "page_count": page_count,
        "redaction_region_count": redaction_region_count,
        "policy_id": policy_id,
        "policy_version": policy_version,
        "verifier_version": VERIFIER_VERSION,
        "coverage": cov,
        "checks": [c.to_receipt_dict() for c in verification.checks],
        "passed": verification.passed,
        "limitations": list(DEFAULT_LIMITATIONS),
        "signature": None,
    }

    if signing_private_key_path is not None:
        priv = load_pem_private_key(signing_private_key_path.read_bytes(), password=None)
        if not isinstance(priv, Ed25519PrivateKey):
            raise RedactionError(ErrorCode.RECEIPT_INVALID, "Signing key must be Ed25519")
        sig = priv.sign(_canonical_receipt_bytes(receipt))
        receipt["signature"] = {
            "algorithm": "Ed25519",
            "key_id": key_id,
            "value_b64": base64.b64encode(sig).decode("ascii"),
        }

    schema = json.loads(RECEIPT_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(instance=receipt, schema=schema)
    return receipt


def verify_receipt(
    receipt_path: Path,
    artifact_path: Path,
    *,
    public_key_path: Path | None = None,
) -> dict[str, Any]:
    """Verify receipt schema, output artifact SHA-256 digest, and optional Ed25519 signature."""
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RedactionError(ErrorCode.RECEIPT_INVALID, f"Invalid receipt JSON: {exc}") from exc

    schema = json.loads(RECEIPT_SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=receipt, schema=schema)
    except jsonschema.ValidationError as exc:
        raise RedactionError(ErrorCode.RECEIPT_INVALID, f"Receipt schema error: {exc}") from exc

    actual_hash = sha256_file(artifact_path)
    if receipt["output_sha256"] != actual_hash:
        raise RedactionError(
            ErrorCode.RECEIPT_INVALID,
            "Artifact SHA-256 digest does not match receipt output_sha256",
            details={"expected": receipt["output_sha256"], "actual": actual_hash},
        )

    if not receipt.get("passed"):
        raise RedactionError(ErrorCode.RECEIPT_INVALID, "Receipt records failed verification")

    sig_obj = receipt.get("signature")
    signature_verified = False
    if sig_obj is not None:
        if public_key_path is None:
            raise RedactionError(
                ErrorCode.RECEIPT_INVALID,
                "Receipt is signed but no public key was provided for verification",
            )
        pub = load_pem_public_key(public_key_path.read_bytes())
        if not isinstance(pub, Ed25519PublicKey):
            raise RedactionError(ErrorCode.RECEIPT_INVALID, "Public key must be Ed25519")
        try:
            sig_bytes = base64.b64decode(sig_obj["value_b64"], validate=True)
            pub.verify(sig_bytes, _canonical_receipt_bytes(receipt))
            signature_verified = True
        except (ValueError, InvalidSignature) as exc:
            raise RedactionError(
                ErrorCode.RECEIPT_INVALID, f"Receipt Ed25519 signature verification failed: {exc}"
            ) from exc
    elif public_key_path is not None:
        raise RedactionError(
            ErrorCode.RECEIPT_INVALID,
            "Public key provided for signature verification, but receipt is unsigned",
        )

    return {
        "valid": True,
        "output_sha256": actual_hash,
        "signature_verified": signature_verified,
        "receipt_id": receipt["receipt_id"],
    }
