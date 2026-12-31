"""Unit tests for privacy-preserving receipts and Ed25519 verification (A16, A17)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.errors import ErrorCode, RedactionError
from core.receipt import build_public_receipt, generate_ed25519_keypair, verify_receipt
from core.verify import CheckResult, VerificationReport


@pytest.mark.unit
def test_receipt_privacy_and_digest_and_signature(tmp_path: Path) -> None:
    artifact = tmp_path / "disclosed_secret_source_name.pdf"
    artifact.write_bytes(b"%PDF-1.7 synthetic artifact bytes")

    priv = tmp_path / "priv.pem"
    pub = tmp_path / "pub.pem"
    key_id = generate_ed25519_keypair(priv, pub)

    report = VerificationReport(
        passed=True,
        checks=[CheckResult("pypdf_parse", True, "OK")],
        poppler_available=True,
        disagreement_detected=False,
    )
    receipt = build_public_receipt(
        output_path=artifact,
        output_format="pdf",
        page_count=1,
        redaction_region_count=2,
        policy_id="test-policy",
        policy_version="1.0.0",
        verification=report,
        signing_private_key_path=priv,
        key_id=key_id,
    )

    serialized = json.dumps(receipt)
    # A17: No source filename, source hash, text, or coordinates in public receipt
    assert "disclosed_secret_source_name" not in serialized
    assert "source_sha256" not in receipt
    assert "regions" not in receipt
    assert "bbox" not in serialized

    rcpt_path = tmp_path / "receipt.json"
    rcpt_path.write_text(serialized, encoding="utf-8")

    verified = verify_receipt(rcpt_path, artifact, public_key_path=pub)
    assert verified["valid"] is True
    assert verified["signature_verified"] is True

    # A16: Tamper artifact -> digest mismatch
    artifact.write_bytes(b"%PDF-1.7 modified artifact bytes")
    with pytest.raises(RedactionError) as exc_info:
        verify_receipt(rcpt_path, artifact, public_key_path=pub)
    assert exc_info.value.code == ErrorCode.RECEIPT_INVALID

    # Restore artifact and tamper receipt signature -> signature failure
    artifact.write_bytes(b"%PDF-1.7 synthetic artifact bytes")
    tampered = dict(receipt)
    tampered["redaction_region_count"] = 99
    rcpt_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(RedactionError) as exc_info2:
        verify_receipt(rcpt_path, artifact, public_key_path=pub)
    assert exc_info2.value.code == ErrorCode.RECEIPT_INVALID
