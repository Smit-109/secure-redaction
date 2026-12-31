"""Integration test proving offline execution with network sockets disabled (A18)."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from core.detect import detect_sensitive_regions
from core.jobs import execute_redaction_job
from fixtures.synthetic.generator import SyntheticCorpus


@pytest.mark.integration
def test_runtime_works_with_network_disabled(
    corpus: SyntheticCorpus, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A18: Detection (including offline RapidOCR), redaction, and verify succeed offline."""

    def blocked_connect(*args: object, **kwargs: object) -> None:
        raise OSError("Network disabled in offline test")

    monkeypatch.setattr(socket.socket, "connect", blocked_connect)

    rep = detect_sensitive_regions(corpus.scanned_pdf)
    approved = rep.suggested_plan.model_copy(
        update={"regions": [r.model_copy(update={"status": "accepted"}) for r in rep.suggested_plan.regions]}
    )
    out_pdf = tmp_path / "offline_out.pdf"
    res = execute_redaction_job(corpus.scanned_pdf, approved, out_pdf, coverage=rep.coverage)
    assert res.verification.passed is True
    assert out_pdf.exists()
