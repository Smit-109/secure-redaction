"""Adversarial privacy tests ensuring logs, error messages, and receipts omit sensitive text (A17, A23)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.api.local_app import LocalWorkbenchState, create_local_app
from core.detect import detect_sensitive_regions
from core.jobs import execute_redaction_job
from fixtures.synthetic.generator import CANARY_EMAIL, CANARY_PHONE, CANARY_TEXT, SyntheticCorpus


@pytest.mark.adversarial
def test_logs_and_api_responses_omit_sensitive_canaries(
    corpus: SyntheticCorpus, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A17: Detection, API responses, receipts, and captured logs never emit raw canary strings."""
    with caplog.at_level(logging.DEBUG):
        rep = detect_sensitive_regions(corpus.basic_pdf)
        approved = rep.suggested_plan.model_copy(
            update={
                "regions": [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]
            }
        )
        out_pdf = tmp_path / "out.pdf"
        rcpt_path = tmp_path / "rcpt.json"
        execute_redaction_job(corpus.basic_pdf, approved, out_pdf, receipt_path=rcpt_path)

    all_logs = caplog.text
    rcpt_text = rcpt_path.read_text(encoding="utf-8")
    for secret in (CANARY_TEXT, CANARY_EMAIL, CANARY_PHONE):
        assert secret not in all_logs
        assert secret not in rcpt_text

    # Also verify local API detect response masks sensitive values
    state = LocalWorkbenchState(session_token="tok-priv", allow_test_host=True)
    client = TestClient(create_local_app(state))
    try:
        headers = {"Authorization": "Bearer tok-priv"}
        r1 = client.post(
            "/api/sessions",
            headers=headers,
            files={"file": ("secret_filename.pdf", corpus.basic_pdf.read_bytes(), "application/pdf")},
        )
        sid = r1.json()["session_id"]
        r2 = client.post(f"/api/sessions/{sid}/detect", headers=headers)
        body = r2.text
        assert CANARY_EMAIL not in body
        assert CANARY_PHONE not in body
        assert CANARY_TEXT not in body
    finally:
        state.cleanup_all()
