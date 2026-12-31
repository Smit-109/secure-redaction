"""Integration tests for end-to-end PDF redaction pipeline and CLI (A01, A02, A19)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core.ingest import inspect_document
from core.jobs import execute_redaction_job
from core.plan import PlanRegion, RedactionPlan
from core.receipt import verify_receipt
from core.storage import sha256_file
from fixtures.synthetic.generator import (
    CANARY_EMAIL,
    CANARY_PHONE,
    CANARY_TEXT,
    SyntheticCorpus,
)


@pytest.mark.integration
def test_end_to_end_pdf_vertical_slice(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    src_hash_before = sha256_file(corpus.basic_pdf)
    info = inspect_document(corpus.basic_pdf)
    x0, y0, x1, y1 = corpus.basic_canary_pdf_rect

    plan = RedactionPlan.create_for_document(
        info,
        [
            PlanRegion(
                region_id="r1",
                page_index=0,
                coord_space="pdf_points_media",
                bbox=[x0, y0, x1, y1],
                source_type="manual",
                status="accepted",
            )
        ],
        render_dpi=150,
    )

    out_pdf = tmp_path / "redacted.pdf"
    receipt_json = tmp_path / "receipt.json"
    result = execute_redaction_job(
        corpus.basic_pdf,
        plan,
        out_pdf,
        receipt_path=receipt_json,
        canaries=[CANARY_TEXT, CANARY_EMAIL, CANARY_PHONE],
    )

    # A01: Source unchanged
    assert sha256_file(corpus.basic_pdf) == src_hash_before
    # A02: Output exists, verified, receipt matches
    assert out_pdf.exists()
    assert receipt_json.exists()
    assert result.verification.passed is True
    assert result.verification.poppler_available is True
    rec_check = verify_receipt(receipt_json, out_pdf)
    assert rec_check["valid"] is True


@pytest.mark.integration
def test_cli_end_to_end_and_exit_codes(corpus: SyntheticCorpus, tmp_path: Path) -> None:
    plan_path = tmp_path / "plan.json"
    out_pdf = tmp_path / "cli_out.pdf"
    rcpt_path = tmp_path / "cli_rcpt.json"
    x0, y0, x1, y1 = corpus.basic_canary_pdf_rect

    # 1. plan-init
    p1 = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "plan-init",
            str(corpus.basic_pdf),
            "--out",
            str(plan_path),
            "--region",
            f"0:pdf:{x0},{y0},{x1},{y1}",
            "--dpi",
            "150",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p1.returncode == 0, p1.stderr

    # 2. dry-run
    p_dry = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "redact",
            str(corpus.basic_pdf),
            "--plan",
            str(plan_path),
            "--out",
            str(out_pdf),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_dry.returncode == 0, p_dry.stderr
    assert not out_pdf.exists()

    # 3. redact
    p2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "redact",
            str(corpus.basic_pdf),
            "--plan",
            str(plan_path),
            "--out",
            str(out_pdf),
            "--receipt",
            str(rcpt_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p2.returncode == 0, p2.stderr
    assert out_pdf.exists()

    # 4. verify & receipt-verify
    p3 = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "verify",
            str(out_pdf),
            "--plan",
            str(plan_path),
            "--canary",
            CANARY_TEXT,
            "--canary",
            CANARY_EMAIL,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p3.returncode == 0, p3.stderr
    assert json.loads(p3.stdout)["passed"] is True

    p4 = subprocess.run(
        [
            sys.executable,
            "-m",
            "cli.main",
            "receipt-verify",
            str(rcpt_path),
            str(out_pdf),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p4.returncode == 0, p4.stderr

    # 5. A19: malformed input yields nonzero machine-readable error
    p_err = subprocess.run(
        [sys.executable, "-m", "cli.main", "inspect", str(corpus.malformed_pdf)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_err.returncode != 0
    err_json = json.loads(p_err.stderr.strip())
    assert err_json["error_code"] == "MALFORMED_PDF"
